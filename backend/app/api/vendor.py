"""Vendor dashboard (role ``vendor``).

A vendor sees only tickets whose owner is its ``vendor_id``; a worker sees the ones
assigned to them or to nobody. Briefs are built from ``tickets.brief`` and the flat's
name, address and floor, never from the stay: no guest surname and no complaint
history, and every text that goes out is scrubbed of the surnames of the flat's guests.
Every action writes a ``ticket_updates`` row and emits a ``ticket_update`` event, so
the agent re-plans.
"""

import re
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Annotated, Any, Literal

import sqlalchemy as sa
from fastapi import APIRouter, Depends, Query, Response
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field
from sqlalchemy.dialects.postgresql import Range

from app.api.deps import ApiError, get_services, jsonable, page
from app.cases.service import ensure_case
from app.db.models import (
    OPEN_TICKET_STATUSES,
    cases,
    planning_work,
    properties,
    reservations,
    ticket_updates,
    tickets,
    units,
    uploads,
    vendor_hours,
    vendor_time_off,
    vendor_workers,
    vendors,
)
from app.db.session import Row, Tx
from app.identity.claims import VENDOR, Claims
from app.identity.scope import not_found, vendor_tickets
from app.ingest import credentials as vault_store
from app.ingest.redact import Scope
from app.planning import service as planning
from app.routing.leak import LEAK_ASSESSMENT, available_assessors
from app.services import Services
from app.tickets import decisions
from app.tickets.proof import any_satisfies
from app.tickets.service import TicketError, add_update, notify_sessions, transition
from app.vendors import store
from app.vendors.availability import LOCAL, fmt, local

router = APIRouter(tags=["vendor"])

Svc = Annotated[Services, Depends(get_services)]
Who = Annotated[Claims, Depends(VENDOR)]

ACCESS_MARGIN = timedelta(hours=2)
LIVE_STAYS = ("booked", "confirmed", "pre_checkin", "during_stay")
ACCESS_KINDS = (
    ("building_code", "Building door"),
    ("door_code", "Flat door"),
    ("key_box", "Key box"),
    ("backup_key", "Backup key box"),
)


# --------------------------------------------------------------------------- bodies


class OfferSlot(BaseModel):
    at: AwareDatetime
    price_note: str | None = None
    callout_eur: float | None = Field(default=None, ge=0)


class OfferIn(BaseModel):
    slots: list[OfferSlot] = Field(min_length=1, max_length=6)


class AssignmentAction(BaseModel):
    offer_generation: int | None = Field(default=None, ge=0)


class AcceptIn(AssignmentAction):
    planned_at: AwareDatetime | None = None
    worker_id: int | None = None


class EntryRequestIn(BaseModel):
    planned_at: AwareDatetime | None = None


class DeclineIn(AssignmentAction):
    reason: str = Field(min_length=1, max_length=2000)


class UpdateIn(BaseModel):
    note: str | None = Field(default=None, max_length=4000)
    blocked_on: str | None = None
    eta: AwareDatetime | None = None
    cost_estimate_eur: Decimal | None = Field(default=None, ge=0, max_digits=10, decimal_places=2)
    photos: list[str] = []


class DoneIn(AssignmentAction):
    note: str | None = Field(default=None, max_length=4000)
    photos: list[str] = []
    reading: dict[str, Any] | None = None


class HourIn(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    weekday: int = Field(ge=1, le=7)
    from_: time = Field(alias="from")
    to: time
    mode: Literal["regular", "emergency"] = "regular"
    callout_eur: float | None = Field(default=None, ge=0)
    price_note: str | None = None
    valid_on: dict[Literal["from", "to"], date] | None = None


class AvailabilityIn(BaseModel):
    hours: list[HourIn]
    max_parallel_jobs: int | None = Field(default=None, ge=1, le=50)


class TimeOffIn(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    from_: AwareDatetime = Field(alias="from")
    to: AwareDatetime
    worker_id: int | None = None
    reason: str | None = Field(default=None, max_length=500)


# --------------------------------------------------------------------------- helpers


def _vendor_id(claims: Claims) -> int:
    if claims.vendor_id is None:
        raise ApiError(403, "no_vendor", "These claims name no vendor")
    return claims.vendor_id


def _ticket_error(exc: TicketError) -> ApiError:
    return ApiError(exc.status, exc.code, str(exc))


def _store_error(exc: store.StoreError) -> ApiError:
    return ApiError(exc.status, exc.code, str(exc), exc.details)


def _require_current_offer(job: Row, body: AssignmentAction) -> None:
    if body.offer_generation != job["offer_count"]:
        raise ApiError(409, "assignment_changed", "This offer changed. Reload the assignment.")


async def _ticket(tx: Tx, claims: Claims, ticket_id: int, *, lock: bool = False) -> Row:
    stmt = tx.select(tickets, tickets.c.id == ticket_id, *vendor_tickets(claims))
    row = await tx.first(stmt.with_for_update() if lock else stmt)
    if row is None:
        raise not_found("ticket")
    return row


async def _units(tx: Tx, unit_ids: list[str | None]) -> dict[str, dict[str, Any]]:
    ids = sorted({u for u in unit_ids if u})
    if not ids:
        return {}
    rows = await tx.all(tx.select(units, units.c.resource_id.in_(ids)))
    parents = {r["property_id"] for r in rows} | {r["building_id"] for r in rows}
    props = {
        p["resource_id"]: p
        for p in await tx.all(
            tx.select(properties, properties.c.resource_id.in_([p for p in parents if p]))
        )
    }

    def address(*ids: str | None) -> str | None:
        for pid in ids:
            raw = (props.get(pid or "") or {}).get("raw") or {}
            full = (((raw.get("profile") or {}).get("address")) or {}).get("fullAddress")
            if full:
                return full
        return None

    out = {}
    for u in rows:
        prof = (u["raw"] or {}).get("profile") or {}
        out[u["resource_id"]] = {
            "name": u["name"],
            "address": address(u["building_id"], u["property_id"]),
            "floor": prof.get("floor"),
            "location_in_building": prof.get("locationInBuilding"),
            "city": u["city"],
            "property_id": u["property_id"],
        }
    return out


async def _guest_names(tx: Tx, rows: list[Row]) -> re.Pattern | None:
    """Surnames (and full names) of every guest of these flats, to scrub from briefs."""
    unit_ids = sorted({r["unit_id"] for r in rows if r["unit_id"]})
    rsv_ids = sorted({r["reservation_id"] for r in rows if r["reservation_id"]})
    if not unit_ids and not rsv_ids:
        return None
    stays = await tx.all(
        tx.select_cols(
            reservations, reservations.c.guest_last_name, reservations.c.guest_name
        ).where(
            sa.or_(
                reservations.c.unit_id.in_(unit_ids or [""]),
                reservations.c.resource_id.in_(rsv_ids or [""]),
            )
        )
    )
    names = {
        n.strip()
        for s in stays
        for n in (s["guest_name"], s["guest_last_name"])
        if n and len(n.strip()) >= 2
    }
    if not names:
        return None
    alts = "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True))
    return re.compile(rf"(?<!\w)(?:{alts})(?!\w)", re.IGNORECASE)


def _scrub(obj: Any, pattern: re.Pattern | None) -> Any:
    if pattern is None:
        return obj
    if isinstance(obj, str):
        return pattern.sub("the guest", obj)
    if isinstance(obj, dict):
        return {k: _scrub(v, pattern) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_scrub(v, pattern) for v in obj]
    return obj


def _summary(t: Row, info: dict[str, dict[str, Any]]) -> dict[str, Any]:
    unit = info.get(t["unit_id"] or "", {})
    return {
        "id": t["id"],
        "title": t["title"],
        "trade": t["trade"],
        "unit_name": unit.get("name"),
        "address": unit.get("address"),
        "planned_at": t["planned_at"],
        "answer_by": t["answer_by"],
        "due_at": t["due_at"],
        "status": t["status"],
        "rank_band": t["rank_band"],
        "rank_score": t["rank_score"],
        "rank_reasons": list(t["rank_reasons"] or []),
        "worker_id": t["worker_id"],
    }


async def _summaries(tx: Tx, rows: list[Row]) -> list[dict[str, Any]]:
    info = await _units(tx, [r["unit_id"] for r in rows])
    names = await _guest_names(tx, rows)
    work = (
        {
            item["ticket_id"]: item
            for item in await tx.all(
                tx.select(planning_work, planning_work.c.ticket_id.in_([row["id"] for row in rows]))
            )
        }
        if rows
        else {}
    )
    return [
        _scrub(
            {
                **_summary(row, info),
                "planner_managed": row["id"] in work,
                "started_at": work[row["id"]]["started_at"] if row["id"] in work else None,
                "offer_generation": row["offer_count"],
            },
            names,
        )
        for row in rows
    ]


def _clean_note(services: Services, text: str | None, t: Row, prop: str | None) -> str | None:
    """No credential value is stored from a vendor's free text."""
    if not text:
        return text
    scrubbed, _ = services.redactor.scrub(text, Scope(t["reservation_id"], t["unit_id"], prop))
    return scrubbed


async def _property_of(tx: Tx, unit_id: str | None) -> str | None:
    unit = await tx.get(units, unit_id) if unit_id else None
    return unit["property_id"] if unit else None


async def _live_stay(tx: Tx, unit_id: str, at: datetime) -> Row | None:
    """The stay whose guest is in the flat at ``at`` (check-in time to check-out time)."""
    day = local(at).date()
    rows = await tx.all(
        tx.select(
            reservations,
            reservations.c.unit_id == unit_id,
            reservations.c.lifecycle_state.in_(LIVE_STAYS),
            reservations.c.arrival_date <= day,
            reservations.c.departure_date >= day,
        )
    )
    for r in rows:
        start = datetime.combine(
            r["arrival_date"], time.fromisoformat(r["check_in_time"] or "15:00"), LOCAL
        )
        end = datetime.combine(
            r["departure_date"], time.fromisoformat(r["check_out_time"] or "11:00"), LOCAL
        )
        if start <= at < end:
            return r
    return None


def _entry_consent(row: Row) -> bool:
    dec = row["decision"] or {}
    about = dec.get("consent_kind") or dec.get("about") or dec.get("subject")
    if about:
        return str(about).lower() == "entry"
    return not re.search(r"\b(move|cancel)", row["title"] or "", re.IGNORECASE)


async def _consent_for(tx: Tx, t: Row, stay: Row) -> Row | None:
    """A decided guest-consent ticket in which this stay's guest said yes to entry."""
    brief = t["brief"] or {}
    if t["kind"] == "quote_request" or brief.get("quote_required"):
        request = await tx.get(tickets, brief.get("entry_consent_id"))
        if (
            request
            and request["status"] == "decided"
            and request["reservation_id"] == stay["resource_id"]
            and (request["result"] or {}).get("answer") == "yes"
            and decisions.matches_repair_entry(t, request)
        ):
            return request
        return None

    rows = await tx.all(
        tx.select(
            tickets,
            tickets.c.type == "decision",
            tickets.c.kind == "guest_consent",
            tickets.c.status == "decided",
            tickets.c.reservation_id == stay["resource_id"],
        ).order_by(tickets.c.decided_at.desc())
    )
    for r in rows:
        if (r["result"] or {}).get("answer") == "yes" and _entry_consent(r):
            return r
    return None


async def _how_to_get_in(
    tx: Tx, services: Services, t: Row, info: dict[str, Any], now: datetime
) -> tuple[dict[str, Any] | None, str | None]:
    """Door codes only when the flat is empty or the guest consented, inside the window."""
    if not t["unit_id"]:
        return None, "This job is not in a flat."
    if not decisions.repair_authorized(t):
        if t["kind"] == LEAK_ASSESSMENT:
            return (
                None,
                "Meet the guest and get their permission before entering for the assessment.",
            )
        return None, "Access details are available after the repair quote is approved."
    if (t["brief"] or {}).get("repair_outside_flat"):
        return None, "This repair is outside the flat."
    if t["status"] not in ("accepted", "blocked"):
        return None, "Access details are shown once you have accepted the job."
    work = await tx.get(planning_work, t["id"])
    if work and not work["started_at"]:
        return None, "Start the assignment after Operations confirms vacancy and any earlier work."
    if work:
        from app.planning.calendar import Calendar

        calendar = await Calendar.read(tx, now)
        if calendar.occupied(work, now, now + timedelta(minutes=1), forecast=False):
            return None, "A guest is in the flat or vacancy has not been confirmed."
    planned = t["planned_at"]
    if planned is None:
        return None, "The job has no planned time yet."
    opens, closes = planned - ACCESS_MARGIN, planned + ACCESS_MARGIN
    if not opens <= now <= closes:
        return None, f"Access details are shown from {fmt(opens)} to {fmt(closes)}."
    stay = await _live_stay(tx, t["unit_id"], now)
    consent = await _consent_for(tx, t, stay) if stay else None
    if stay and consent is None:
        return None, "A guest is staying in the flat and has not agreed to a visit."
    handles: list[tuple[str, str]] = []
    for h in (t["brief"] or {}).get("access_handles") or []:
        handles.append(("access", h))
    if info.get("property_id"):
        handles.append(("building_code", f"{{{{cred:{info['property_id']}:building_code}}}}"))
    if stay is not None:
        handles.append(("door_code", f"{{{{cred:{stay['resource_id']}:door_code}}}}"))
    handles.append(("key_box", f"{{{{cred:{t['unit_id']}:key_box}}}}"))
    handles.append(("backup_key", f"{{{{cred:{t['unit_id']}:backup_key}}}}"))
    labels = dict(ACCESS_KINDS)
    codes = []
    seen = set()
    for kind, handle in handles:
        if handle in seen:
            continue
        seen.add(handle)
        value = await vault_store.reveal(tx, services.vault, handle, now)
        if value:
            codes.append({"kind": kind, "label": labels.get(kind, "Access"), "value": value})
    if not codes:
        return None, "No confirmed access code is on file; call Property Management."
    return {
        "codes": codes,
        "flat_empty": stay is None,
        "guest_consented": consent is not None,
        "valid_from": opens,
        "valid_until": closes,
    }, None


def _change_text(body: dict[str, Any]) -> str:
    if body.get("what") or body.get("summary"):
        return str(body.get("what") or body.get("summary"))
    parts = []
    if body.get("outcome"):
        parts.append(str(body["outcome"]).replace("_", " "))
    if body.get("planned_at"):
        try:
            parts.append(f"planned time {fmt(datetime.fromisoformat(body['planned_at']))}")
        except (TypeError, ValueError):
            parts.append("planned time changed")
    if body.get("decided"):
        parts.append("decided")
    if not parts:
        parts = [k.replace("_", " ") for k in sorted(body) if k not in ("reason", "vendor_id")]
    return ", ".join(parts) or "changed"


async def _changes(tx: Tx, t: Row, since: datetime | None, claims: Claims) -> list[dict[str, Any]]:
    """What moved since the vendor last looked: structured changes and picked offers."""
    where = [ticket_updates.c.ticket_id == t["id"], ticket_updates.c.kind == "change"]
    if since is not None:
        where.append(ticket_updates.c.at > since)
    out = [
        {
            "at": u["at"],
            "what": _change_text(u["body"] or {}),
            "reason": (u["body"] or {}).get("reason"),
        }
        for u in await tx.all(tx.select(ticket_updates, *where).order_by(ticket_updates.c.at))
        if u["by"] != claims.sub
    ]
    offers = await tx.all(
        tx.select(
            tickets,
            tickets.c.type == "decision",
            tickets.c.status == "decided",
            tickets.c.decision["for_ticket_id"].astext == str(t["id"]),
            tickets.c.decision["offer"].astext == "true",
        )
    )
    for d in offers:
        if since is not None and d["decided_at"] and d["decided_at"] <= since:
            continue
        picked = (d["result"] or {}).get("option_id")
        option = next(
            (o for o in (d["decision"] or {}).get("options", []) if o.get("id") == picked), None
        )
        what = (
            f"Your offer was answered: {option['label']}" if option else "Your offer was answered"
        )
        out.append(
            {"at": d["decided_at"], "what": what, "reason": (d["result"] or {}).get("reason")}
        )
    return sorted(out, key=lambda c: c["at"] or datetime.min.replace(tzinfo=UTC))


# --------------------------------------------------------------------------- reads


@router.get("/vendor")
async def vendor_home(claims: Who, services: Svc) -> dict[str, Any]:
    vid = _vendor_id(claims)
    now = services.now()
    async with services.db.tx() as tx:
        vendor = await tx.get(vendors, vid)
        if vendor is None:
            raise not_found("vendor")
        rows = await tx.all(
            tx.select(
                tickets, *vendor_tickets(claims), tickets.c.status.in_(OPEN_TICKET_STATUSES)
            ).order_by(
                tickets.c.rank_band.asc(),
                tickets.c.rank_score.desc(),
                sa.func.coalesce(tickets.c.planned_at, tickets.c.answer_by, tickets.c.due_at),
                tickets.c.id,
            )
        )
        items = await _summaries(tx, rows)
    today = local(now).date()

    def planned_day(s: dict[str, Any]) -> date | None:
        return local(s["planned_at"]).date() if s["planned_at"] else None

    return jsonable(
        {
            "vendor": {"id": vendor["id"], "name": vendor["name"]},
            "now": now,
            "today": [
                s
                for s in items
                if s["status"] in ("accepted", "done_claimed") and planned_day(s) == today
            ],
            "awaiting_your_answer": [s for s in items if s["status"] in ("offered", "open")],
            "blocked": [s for s in items if s["status"] in ("blocked", "on_hold")],
            "upcoming": [
                s
                for s in items
                if s["status"] == "accepted" and (planned_day(s) is None or planned_day(s) > today)
            ],
        }
    )


@router.get("/vendor/tickets")
async def vendor_ticket_list(
    claims: Who,
    services: Svc,
    status: str | None = None,
    from_: Annotated[AwareDatetime | None, Query(alias="from")] = None,
    to: AwareDatetime | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: str | None = None,
) -> dict[str, Any]:
    _vendor_id(claims)
    where = list(vendor_tickets(claims))
    if status:
        where.append(tickets.c.status.in_([s.strip() for s in status.split(",") if s.strip()]))
    if from_ is not None:
        where.append(tickets.c.planned_at >= from_)
    if to is not None:
        where.append(tickets.c.planned_at < to)
    async with services.db.tx() as tx:
        rows = await tx.all(
            tx.select(tickets, *where).order_by(
                tickets.c.planned_at.desc().nulls_first(), tickets.c.id.desc()
            )
        )
        items = await _summaries(tx, rows)
    return jsonable(page(items, limit, cursor))


@router.get("/vendor/tickets/{ticket_id}")
async def vendor_ticket(ticket_id: int, claims: Who, services: Svc) -> dict[str, Any]:
    from app.planning.demand import cleanup_blocker, work_notes

    _vendor_id(claims)
    now = services.now()
    async with services.db.tx() as tx:
        t = await _ticket(tx, claims, ticket_id)
        work = await tx.get(planning_work, ticket_id)
        info = (await _units(tx, [t["unit_id"]])).get(t["unit_id"] or "", {})
        changes = await _changes(tx, t, t["seen_by_owner_at"], claims)
        how, why = await _how_to_get_in(tx, services, t, info, now)
        await tx.execute(tx.update(tickets, tickets.c.id == t["id"]).values(seen_by_owner_at=now))
        names = await _guest_names(tx, [t])
        brief = t["brief"] or {}
        blocker = await cleanup_blocker(tx, brief)
    out = _scrub(
        {
            "id": t["id"],
            "title": t["title"],
            "trade": t["trade"],
            "body": brief.get("body"),
            "checklist": brief.get("checklist") or [],
            "notes": work_notes(brief),
            "blocker": blocker,
            "language": t["brief_language"],
            "unit_name": info.get("name"),
            "address": info.get("address"),
            "floor": info.get("floor"),
            "location_in_building": info.get("location_in_building"),
            "planned_at": t["planned_at"],
            "answer_by": t["answer_by"],
            "due_at": t["due_at"],
            "budget_ceiling_eur": t["budget_ceiling_eur"],
            "cost_estimate_eur": t["cost_estimate_eur"],
            "proof_type": t["proof_type"],
            "status": t["status"],
            "worker_id": t["worker_id"],
            "planner_managed": work is not None,
            "offer_generation": t["offer_count"],
            "started_at": work["started_at"] if work else None,
            "changes": changes,
            "how_to_get_in_reason": why,
        },
        names,
    )
    out["how_to_get_in"] = how
    return jsonable(out)


@router.get("/vendor/profile")
async def vendor_profile(claims: Who, services: Svc) -> dict[str, Any]:
    vid = _vendor_id(claims)
    async with services.db.tx() as tx:
        try:
            return jsonable(await store.profile(tx, vid, services.now()))
        except store.StoreError as exc:
            raise _store_error(exc) from exc


# --------------------------------------------------------------------------- ticket actions


@router.post("/vendor/tickets/{ticket_id}/offer")
async def vendor_offer(ticket_id: int, body: OfferIn, claims: Who, services: Svc):
    vid = _vendor_id(claims)
    now = services.now()
    async with services.db.tx() as tx:
        await planning.lock_calendar(tx)
        t = await _ticket(tx, claims, ticket_id, lock=True)
        if await tx.get(planning_work, ticket_id):
            raise ApiError(
                409, "planner_managed", "Decline this slot if Operations needs to replan it"
            )
        if not decisions.repair_authorized(t):
            raise ApiError(409, "quote_required", "Submit the repair quote before offering work")
        if t["status"] not in ("offered", "open", "accepted"):
            raise ApiError(409, "bad_state", f"Ticket is {t['status']}")
        vendor = await tx.get(vendors, vid)
        team = await store.pm_team_for_unit(tx, services, t["unit_id"])
        options = []
        for i, s in enumerate(body.slots, 1):
            cost = []
            if s.callout_eur:
                cost.append(f"{s.callout_eur:.0f} EUR call-out")
            if s.price_note and (not s.callout_eur or "call-out" not in s.price_note):
                cost.append(s.price_note)
            options.append(
                {
                    "id": f"slot{i}",
                    "label": f"{vendor['name']} on {fmt(s.at)}",
                    "at": local(s.at).isoformat(),
                    "cost": "; ".join(cost) or "normal rate",
                    "callout_eur": s.callout_eur,
                    "amount_eur": s.callout_eur,
                    "price_note": s.price_note,
                }
            )
        case_ids = list(t["case_ids"] or ([t["case_id"]] if t["case_id"] else []))
        decide_by = t["answer_by"] if t["answer_by"] and t["answer_by"] > now else None
        dec = await decisions.request(
            tx,
            services,
            kind="choice",
            title=f"Pick a time for: {t['title']}",
            approver_type="team",
            approver_ref=team,
            question=f"{vendor['name']} offers {len(options)} time(s) for '{t['title']}'. "
            "Which one?",
            why="The vendor cannot do the job at the asked time; extra cost needs a person.",
            options=options,
            case_ids=case_ids,
            fault_id=t["fault_id"],
            need_id=t["need_id"],
            reservation_id=t["reservation_id"],
            unit_id=t["unit_id"],
            decide_by=decide_by,
            extra={"for_ticket_id": t["id"], "vendor_id": vid, "offer": True},
        )
        await add_update(
            tx,
            t["id"],
            by=claims.sub,
            kind="offer",
            body={
                "slots": jsonable([s.model_dump() for s in body.slots]),
                "decision_ticket_id": dec["id"],
                "vendor_id": vid,
            },
            at=now,
        )
        await notify_sessions(
            tx,
            services,
            t,
            "offer",
            by=claims.sub,
            extra={"vendor_id": vid, "decision_ticket_id": dec["id"]},
        )
    return jsonable(
        {
            "ticket_id": t["id"],
            "status": t["status"],
            "decision_ticket_id": dec["id"],
            "approver": team,
            "options": options,
        }
    )


@router.post("/vendor/tickets/{ticket_id}/accept")
async def vendor_accept(ticket_id: int, body: AcceptIn, claims: Who, services: Svc):
    vid = _vendor_id(claims)
    now = services.now()
    async with services.db.tx() as tx:
        await planning.lock_calendar(tx)
        # Looked up at vendor level, so a worker learns that a colleague was first.
        row = await tx.first(
            tx.select(
                tickets,
                tickets.c.id == ticket_id,
                tickets.c.owner_type == "vendor",
                tickets.c.owner_ref == str(vid),
            ).with_for_update()
        )
        if row is None:
            raise not_found("ticket")
        work = await tx.get(planning_work, ticket_id)
        if work:
            _require_current_offer(row, body)
        mine = claims.worker_id is None or row["worker_id"] in (None, claims.worker_id)
        if work and row["status"] == "accepted" and mine and row["accepted_by"] == claims.sub:
            if body.planned_at not in (None, row["planned_at"]) or body.worker_id not in (
                None,
                row["worker_id"],
            ):
                raise ApiError(
                    409,
                    "assignment_changed",
                    "The accepted assignment has a reserved person and time",
                )
            return jsonable((await _summaries(tx, [row]))[0])
        if row["status"] not in ("offered", "open") or not mine:
            if not mine and row["status"] not in ("accepted", "blocked", "done_claimed"):
                raise not_found("ticket")
            code = "already_accepted" if row["status"] in ("accepted", "blocked") else "bad_state"
            raise ApiError(409, code, f"Ticket is {row['status']}")
        worker = body.worker_id if body.worker_id is not None else claims.worker_id
        if row["kind"] == LEAK_ASSESSMENT and not decisions.repair_authorized(row):
            if row["answer_by"] and now >= row["answer_by"]:
                raise ApiError(409, "offer_expired", "This assessment offer has expired")
            if worker not in (None, row["worker_id"]):
                raise ApiError(
                    409, "assignment_changed", "The assessment has a reserved technician"
                )
            worker = row["worker_id"]
            from app.planning.calendar import Calendar

            calendar = await Calendar.read(tx, now)
            if not row["planned_at"] or not any(
                (candidate_worker, candidate_vendor) == (worker, vid)
                for *_, candidate_worker, candidate_vendor in available_assessors(
                    calendar, row["unit_id"], row["planned_at"], ticket_id=ticket_id
                )
            ):
                raise ApiError(409, "assignment_changed", "This technician is no longer available")
        if work:
            if worker not in (None, row["worker_id"]) or body.planned_at not in (
                None,
                row["planned_at"],
            ):
                raise ApiError(
                    409, "assignment_changed", "The offer has a reserved person and time"
                )
            worker = row["worker_id"]
            person = await tx.get(vendor_workers, worker) if worker else None
            if (person and person["status"] != "active") or not row["planned_at"]:
                raise ApiError(409, "assignment_changed", "This assignment is no longer available")
            from app.planning.calendar import Calendar

            calendar = await Calendar.read(tx, now)
            assignment = calendar.assignment(row)
            scheduled = [
                slot for job in calendar.tickets.values() if (slot := calendar.assignment(job))
            ]
            if (
                not assignment
                or now >= assignment.end
                or not calendar.existing_valid(
                    work, row, assignment, work["window_start"], scheduled
                )
            ):
                raise ApiError(409, "assignment_changed", "Operations must replan this slot")
        if claims.worker_id is not None and worker != claims.worker_id:
            raise ApiError(403, "not_your_worker", "A worker accepts only for themselves")
        if worker is not None:
            w = await tx.get(vendor_workers, worker)
            if w is None or w["vendor_id"] != vid:
                raise ApiError(422, "unknown_worker", "No such worker for this vendor")
        if body.planned_at and not decisions.repair_authorized(row):
            raise ApiError(409, "quote_required", "Approve the quote before scheduling repair work")
        planned = body.planned_at or row["planned_at"]
        try:
            row = await transition(
                tx,
                services,
                row,
                "accepted",
                by=claims.sub,
                accepted_by=claims.sub,
                accepted_at=now,
                planned_at=planned,
                worker_id=worker,
            )
        except TicketError as exc:
            raise _ticket_error(exc) from exc
        await add_update(
            tx,
            row["id"],
            by=claims.sub,
            kind="change",
            body={
                "outcome": "accepted",
                "vendor_id": vid,
                "worker_id": worker,
                "planned_at": planned.isoformat() if planned else None,
            },
            at=now,
        )
        await notify_sessions(
            tx,
            services,
            row,
            "accepted",
            by=claims.sub,
            extra={"vendor_id": vid, "planned_at": planned.isoformat() if planned else None},
        )
        items = await _summaries(tx, [row])
    return jsonable(items[0])


@router.post("/vendor/tickets/{ticket_id}/start")
async def vendor_start(ticket_id: int, body: AssignmentAction, claims: Who, services: Svc):
    now = services.now()
    async with services.db.tx() as tx:
        await planning.lock_calendar(tx)
        job = await _ticket(tx, claims, ticket_id, lock=True)
        work = await tx.get(planning_work, ticket_id)
        if not work:
            raise ApiError(409, "not_planned", "This ticket has no Operations assignment")
        _require_current_offer(job, body)
        if work["started_at"]:
            return jsonable(
                {"id": ticket_id, "status": "in_progress", "started_at": work["started_at"]}
            )
        try:
            actual = await planning.ensure_start(tx, services, job, work)
        except planning.PlanningError as exc:
            raise ApiError(409, exc.code, str(exc)) from exc
        await tx.set(
            planning_work,
            ticket_id,
            started_at=now,
            updated_at=now,
            person_key=actual.person_key,
            reserved_period=Range(actual.start, actual.end, bounds="[)"),
        )
        await add_update(
            tx, ticket_id, by=claims.sub, kind="change", body={"outcome": "started"}, at=now
        )
        await transition(tx, services, job, "accepted", by=claims.sub)
        tx.after_commit(lambda: planning.publish_change(services, [job["unit_id"]]))
    return jsonable({"id": ticket_id, "status": "in_progress", "started_at": now})


async def _cancel_entry_request(
    tx: Tx, services: Services, job: Row, request: Row | None, by: str
) -> None:
    if (
        request
        and request["kind"] == "guest_consent"
        and (request["decision"] or {}).get("for_ticket_id") == job["id"]
        and request["status"] == "open"
    ):
        await transition(tx, services, request, "cancelled", by=by)


@router.post("/vendor/tickets/{ticket_id}/request-entry")
async def request_entry(
    ticket_id: int, claims: Who, services: Svc, body: EntryRequestIn | None = None
) -> dict[str, Any]:
    vendor_id = _vendor_id(claims)
    now = services.now()
    async with services.db.tx() as tx:
        await planning.lock_calendar(tx)
        job = await _ticket(tx, claims, ticket_id, lock=True)
        if await tx.get(planning_work, ticket_id):
            raise ApiError(
                409, "planner_managed", "Start the assigned visit after confirmed vacancy"
            )
        brief = job["brief"] or {}
        if not (job["kind"] == "quote_request" or brief.get("quote_required")):
            raise ApiError(409, "not_quote_repair", "Use the existing entry process for this job")
        if not decisions.repair_authorized(job) or job["status"] not in ("accepted", "blocked"):
            raise ApiError(
                409, "quote_required", "Approve the repair quote before requesting entry"
            )
        if not job["unit_id"] or brief.get("repair_outside_flat"):
            raise ApiError(409, "entry_not_needed", "This repair does not require entry to a flat")
        planned = ((body.planned_at if body else None) or job["planned_at"] or now).astimezone(UTC)
        if planned + ACCESS_MARGIN <= now:
            raise ApiError(409, "visit_passed", "Choose a new time for the visit")
        stay = await _live_stay(tx, job["unit_id"], planned)
        if stay is None:
            raise ApiError(409, "no_guest_at_visit", "No guest is staying in the flat at that time")
        reservation_id = stay["resource_id"]
        case = await tx.get(cases, job["case_id"])
        job_stay = job["reservation_id"] or (case["reservation_id"] if case else None)
        if job_stay and reservation_id != job_stay:
            raise ApiError(409, "visit_stay_mismatch", "Choose a time within this repair's stay")
        checkout = datetime.combine(
            stay["departure_date"], time.fromisoformat(stay["check_out_time"] or "11:00"), LOCAL
        )
        deadline = min(planned + ACCESS_MARGIN, checkout)
        if deadline <= now:
            raise ApiError(409, "visit_passed", "Choose a new time for the visit")

        existing = await tx.get(tickets, brief.get("entry_consent_id"))
        if (
            existing
            and planned == job["planned_at"]
            and existing["reservation_id"] == reservation_id
            and decisions.matches_repair_entry(job, existing)
            and existing["status"] in ("open", "decided")
        ):
            consent = existing
        else:
            await _cancel_entry_request(tx, services, job, existing, claims.sub)
            if case is None or case["reservation_id"] != reservation_id:
                case, _ = await ensure_case(tx, services, reservation_id=reservation_id)
            same_case = job["case_id"] == case["id"]
            consent = await decisions.request(
                tx,
                services,
                kind="guest_consent",
                title="May the technician enter your flat?",
                approver_type="guest",
                approver_ref=reservation_id,
                question=f"May the technician enter your flat for the repair on {fmt(planned)}?",
                options=[{"id": "yes", "label": "Yes"}, {"id": "no", "label": "No"}],
                decide_by=deadline,
                case_ids=[case["id"]],
                fault_id=job["fault_id"],
                need_id=job["need_id"] if same_case else None,
                reservation_id=reservation_id,
                unit_id=job["unit_id"],
                extra={
                    "consent_kind": "entry",
                    "for_ticket_id": job["id"],
                    "vendor_id": vendor_id,
                    "repair_quote_update_id": brief["quote"]["update_id"],
                    "visit_at": planned.isoformat(),
                },
            )
            job = await transition(
                tx,
                services,
                job,
                job["status"],
                by=claims.sub,
                planned_at=planned,
                brief={**brief, "entry_consent_id": consent["id"]},
            )
            update = {"outcome": "entry_requested", "consent_ticket_id": consent["id"]}
            await add_update(tx, job["id"], by=claims.sub, kind="change", body=update, at=now)
            await notify_sessions(tx, services, job, "entry_requested", by=claims.sub, extra=update)

    answer = (consent["result"] or {}).get("answer")
    status = {"yes": "granted", "no": "declined"}.get(answer, "open")
    return jsonable(
        {
            "id": job["id"],
            "consent_ticket_id": consent["id"],
            "planned_at": planned,
            "status": status,
        }
    )


@router.post("/vendor/tickets/{ticket_id}/decline")
async def vendor_decline(ticket_id: int, body: DeclineIn, claims: Who, services: Svc):
    vid = _vendor_id(claims)
    now = services.now()
    async with services.db.tx() as tx:
        await planning.lock_calendar(tx)
        t = await _ticket(tx, claims, ticket_id, lock=True)
        if t["status"] not in ("offered", "open", "accepted"):
            raise ApiError(409, "bad_state", f"Ticket is {t['status']}")
        team = await store.pm_team_for_unit(tx, services, t["unit_id"])
        reason = _clean_note(services, body.reason, t, await _property_of(tx, t["unit_id"]))
        if work := await tx.get(planning_work, ticket_id):
            _require_current_offer(t, body)
            try:
                await planning.decline(
                    tx,
                    services,
                    t,
                    work,
                    by=claims.sub,
                    reason=reason or "Declined",
                    worker_id=claims.worker_id,
                )
            except planning.PlanningError as exc:
                raise ApiError(409, exc.code, str(exc)) from exc
            return {"id": ticket_id, "status": "open", "handed_to": "central_ops"}
        excluded = sorted(set(t["excluded_vendor_ids"] or []) | {vid})
        await add_update(
            tx,
            t["id"],
            by=claims.sub,
            kind="note",
            body={"note": reason, "outcome": "declined", "vendor_id": vid},
            at=now,
        )
        try:
            row = await transition(
                tx,
                services,
                t,
                "open",
                by=claims.sub,
                owner_type="team",
                owner_ref=team,
                excluded_vendor_ids=excluded,
                worker_id=None,
                accepted_by=None,
                accepted_at=None,
            )
        except TicketError as exc:
            raise _ticket_error(exc) from exc
        await notify_sessions(
            tx,
            services,
            row,
            "declined",
            by=claims.sub,
            extra={"vendor_id": vid, "reason": reason},
        )
    return {"id": ticket_id, "status": "open", "handed_to": team}


async def _uploaded_photos(tx: Tx, claims: Claims, urls: list[str]) -> list[str]:
    """Resolve vendor-supplied proof to images uploaded by the acting persona."""
    tokens = []
    for url in urls:
        match = re.fullmatch(r"/api/v1/(?:uploads|ui/media)/([A-Za-z0-9_-]+)", url)
        if not match:
            raise ApiError(422, "invalid_photo", "Attach a photo uploaded by this vendor")
        tokens.append(match[1])
    if tokens:
        found = await tx.scalars(
            tx.select_cols(uploads, uploads.c.token).where(
                uploads.c.token.in_(tokens),
                uploads.c.mime.like("image/%"),
                uploads.c.created_by == claims.sub,
            )
        )
        if set(tokens) != set(found):
            raise ApiError(422, "invalid_photo", "Attach a photo uploaded by this vendor")
    return [f"/api/v1/uploads/{token}" for token in dict.fromkeys(tokens)]


async def _submit_repair_quote(
    tx: Tx,
    services: Services,
    job: Row,
    claims: Claims,
    property_id: str | None,
    estimate: Decimal,
    update_body: dict[str, Any],
) -> Row:
    if job["type"] != "job":
        raise ApiError(422, "not_a_job", "A quote must belong to a repair job")
    if not update_body["note"] or not update_body["note"].strip():
        raise ApiError(422, "quote_scope_required", "Describe the work covered by the quote")
    brief = job["brief"] or {}
    previous = brief.get("quote") or {}
    if previous.get("update_id"):
        update = await tx.get(ticket_updates, previous["update_id"])
        if update and update["body"] == update_body and previous["status"] == "approved":
            return job
        if previous["status"] == "pending":
            pending_id = previous["decision_ticket_id"]
            pending = await tx.first(
                tx.select(tickets, tickets.c.id == pending_id).with_for_update()
            )
            if pending and pending["status"] == "open":
                if update and update["body"] == update_body:
                    return job
                await transition(tx, services, pending, "cancelled", by=claims.sub)

    rules = await services.permission.property_rules(property_id or "")
    threshold = Decimal(str(rules.consent_threshold_eur))
    ceiling = job["budget_ceiling_eur"]
    estimate_only = job["kind"] == "quote_request" or brief.get("quote_required")
    assessment = job["kind"] == LEAK_ASSESSMENT
    over_ceiling = ceiling is not None and estimate > ceiling
    owner_required = (assessment and estimate > 0) or (
        estimate > threshold and (estimate_only or ceiling is None or over_ceiling)
    )
    team_required = over_ceiling and not (estimate_only and ceiling == 0)
    owner = (rules.managers or [{}])[0].get("sub")
    if owner_required and (not property_id or not owner):
        raise ApiError(
            409, "quote_approver_unavailable", "No property owner can approve this quote"
        )

    if entry_id := brief.get("entry_consent_id"):
        await _cancel_entry_request(tx, services, job, await tx.get(tickets, entry_id), claims.sub)
        brief = {key: value for key, value in brief.items() if key != "entry_consent_id"}
    vendor_id = _vendor_id(claims)
    source = await add_update(
        tx, job["id"], by=claims.sub, kind="estimate", body=update_body, at=services.now()
    )
    resume_status = (
        previous["resume_status"]
        if previous.get("status") == "pending"
        else "on_hold"
        if job["status"] == "on_hold"
        else "accepted"
    )
    quote = {
        "update_id": source["id"],
        "decision_ticket_id": None,
        "vendor_id": vendor_id,
        "resume_status": resume_status,
    }
    fields: dict[str, Any] = {"cost_estimate_eur": estimate}
    if assessment:
        fields["planned_at"] = None
    if owner_required or team_required:
        vendor = await tx.get(vendors, vendor_id)
        if owner_required:
            kind, approver_type, approver_ref = "owner_consent", "property_manager", owner
            options = []
            why = (
                "Paid repairs after a leak assessment need the owner's approval."
                if assessment
                else f"The quote exceeds the property's approval threshold of {threshold:.2f} EUR."
            )
        else:
            kind, approver_type = "choice", "team"
            approver_ref = await store.pm_team_for_unit(tx, services, job["unit_id"])
            why = f"The quote exceeds the job's approved limit of {ceiling:.2f} EUR."
            options = [
                {
                    "id": "go_ahead",
                    "label": f"Approve the quote of {estimate:.2f} EUR",
                    "amount_eur": float(estimate),
                },
                {"id": "stop", "label": "Decline and stop the work"},
            ]
        decision = await decisions.request(
            tx,
            services,
            kind=kind,
            title=f"Approve repair quote: {job['title']}",
            approver_type=approver_type,
            approver_ref=approver_ref,
            question=f"{vendor['name']} quoted {estimate:.2f} EUR. Approve this repair?",
            why=why,
            options=options,
            amount_eur=float(estimate),
            limits={
                "consent_threshold_eur": float(threshold),
                "previous_budget_ceiling_eur": float(ceiling) if ceiling is not None else None,
            },
            case_ids=list(
                dict.fromkeys(
                    [case_id for case_id in [job["case_id"], *job["case_ids"]] if case_id]
                )
            ),
            fault_id=job["fault_id"],
            need_id=job["need_id"],
            reservation_id=job["reservation_id"],
            unit_id=job["unit_id"],
            property_ids=[property_id] if property_id else [],
            extra={
                "for_ticket_id": job["id"],
                "vendor_id": vendor_id,
                "vendor": vendor["name"],
                "quote_update_id": source["id"],
                "quote_ref": f"ticket-update:{source['id']}",
                "quote_scope": update_body["note"],
                "estimate_eur": float(estimate),
                "ceiling_eur": float(ceiling) if ceiling is not None else None,
            },
        )
        quote.update(status="pending", decision_ticket_id=decision["id"], authorization=None)
        status, outcome = "on_hold", "quote_approval_requested"
    else:
        authorization = "existing_cap" if ceiling is not None and ceiling >= estimate else "policy"
        quote.update(status="approved", authorization=authorization)
        fields["budget_ceiling_eur"] = max(estimate, ceiling or 0)
        status = (
            "blocked"
            if update_body["blocked_on"] and resume_status == "accepted"
            else resume_status
        )
        outcome = "quote_approved"

    if assessment and quote["status"] == "approved":
        fields["title"] = "Repair the active water leak"
        brief = {**brief, "notes": update_body["note"]}
    fields["brief"] = {**brief, "quote": quote}
    row = await transition(tx, services, job, status, by=claims.sub, **fields)
    await notify_sessions(
        tx,
        services,
        row,
        outcome,
        by=claims.sub,
        extra={
            "vendor_id": vendor_id,
            "quote_update_id": source["id"],
            "decision_ticket_id": quote["decision_ticket_id"],
        },
    )
    return row


async def _record_vendor_progress(
    tx: Tx,
    services: Services,
    row: Row,
    claims: Claims,
    *,
    blocked_on: str | None,
    eta: datetime | None,
) -> None:
    # Code reaction: blocked or new ETA updates linked fault, flags
    # threatened promises, wakes linked cases, and re-ranks them.
    if blocked_on or eta:
        from app.db.models import promises as promises_tbl
        from app.faults import service as fault_service
        from app.ranking.score import rank_linked, rank_ticket

        if row["fault_id"] and eta:
            vendor = await tx.get(vendors, _vendor_id(claims))
            await fault_service.set_eta(
                tx,
                services,
                row["fault_id"],
                eta_at=eta,
                eta_status="confirmed",
                by=vendor["name"] if vendor else claims.sub,
            )
        linked_cids = list(
            dict.fromkeys(
                [c for c in (row["case_ids"] or []) if c]
                + ([row["case_id"]] if row["case_id"] else [])
            )
        )
        if linked_cids:
            open_proms = await tx.all(
                tx.select(
                    promises_tbl,
                    promises_tbl.c.case_id.in_(linked_cids),
                    promises_tbl.c.status == "open",
                )
            )
            for pr in open_proms:
                if blocked_on or (eta and pr["due_at"] and pr["due_at"] < eta):
                    await tx.set(promises_tbl, pr["id"], status="renegotiated")
            for cid in linked_cids:
                await rank_linked(tx, services, case_id=cid)
        await rank_ticket(tx, services, row["id"])


@router.post("/vendor/tickets/{ticket_id}/update")
async def vendor_update(ticket_id: int, body: UpdateIn, claims: Who, services: Svc):
    vid = _vendor_id(claims)
    now = services.now()
    async with services.db.tx() as tx:
        await planning.lock_calendar(tx)
        t = await _ticket(tx, claims, ticket_id, lock=True)
        if t["status"] not in ("accepted", "blocked", "on_hold"):
            raise ApiError(409, "bad_state", f"Ticket is {t['status']}")
        photos = await _uploaded_photos(tx, claims, body.photos)
        estimate = body.cost_estimate_eur
        property_id = await _property_of(tx, t["unit_id"])
        update_body = {
            "note": _clean_note(services, body.note, t, property_id),
            "blocked_on": body.blocked_on,
            "eta": body.eta.isoformat() if body.eta else None,
            "cost_estimate_eur": float(estimate) if estimate is not None else None,
            "photos": photos,
            "vendor_id": vid,
        }
        if estimate is not None:
            row = await _submit_repair_quote(
                tx, services, t, claims, property_id, estimate, update_body
            )
            quote = row["brief"]["quote"]
            if decisions.repair_authorized(row):
                await _record_vendor_progress(
                    tx, services, row, claims, blocked_on=body.blocked_on, eta=body.eta
                )
            return jsonable(
                {
                    "id": ticket_id,
                    "status": row["status"],
                    "decision_ticket_id": quote["decision_ticket_id"],
                    "cost_estimate_eur": row["cost_estimate_eur"],
                    "budget_ceiling_eur": row["budget_ceiling_eur"],
                }
            )
        if body.blocked_on and t["status"] != "on_hold":
            status, kind, what = "blocked", "blocked", "blocked"
        else:
            status = t["status"]
            kind = "photo" if photos else "note"
            what = kind
        try:
            row = await transition(tx, services, t, status, by=claims.sub)
        except TicketError as exc:
            raise _ticket_error(exc) from exc
        await add_update(tx, t["id"], by=claims.sub, kind=kind, body=update_body, at=now)
        await _record_vendor_progress(
            tx, services, row, claims, blocked_on=body.blocked_on, eta=body.eta
        )
        await notify_sessions(
            tx,
            services,
            row,
            what,
            by=claims.sub,
            extra={"vendor_id": vid},
        )
    return jsonable({"id": ticket_id, "status": row["status"], "decision_ticket_id": None})


@router.post("/vendor/tickets/{ticket_id}/done")
async def vendor_done(ticket_id: int, body: DoneIn, claims: Who, services: Svc):
    vid = _vendor_id(claims)
    now = services.now()
    async with services.db.tx() as tx:
        await planning.lock_calendar(tx)
        t = await _ticket(tx, claims, ticket_id, lock=True)
        work = await tx.get(planning_work, ticket_id)
        proof_type = t["proof_type"]
        submitted_note = body.note
        if work:
            if t["worker_id"] != claims.worker_id:
                raise not_found("ticket")
            if claims.worker_id is not None:
                worker = await tx.get(vendor_workers, claims.worker_id)
                if not worker or worker["vendor_id"] != vid or worker["status"] != "active":
                    raise not_found("ticket")
            _require_current_offer(t, body)
            if not work["started_at"]:
                raise ApiError(
                    409, "work_not_started", "Start the assignment before submitting proof"
                )
            if proof_type == "staff_note":
                submitted_note = (submitted_note or "").strip()
                if not submitted_note:
                    raise ApiError(422, "proof_required", "Enter a note about the completed work")
            if t["status"] == "proven":
                return jsonable(
                    {
                        "id": ticket_id,
                        "status": "proven",
                        "reading": (t["result"] or {}).get("reading"),
                    }
                )
        if not decisions.repair_authorized(t):
            raise ApiError(409, "quote_required", "The repair quote needs approval before work")
        brief = t["brief"] or {}
        if brief.get("quote_required") and not brief.get("repair_outside_flat") and t["unit_id"]:
            stay = await _live_stay(tx, t["unit_id"], t["planned_at"] or now)
            if stay and await _consent_for(tx, t, stay) is None:
                raise ApiError(409, "guest_consent_required", "The guest must agree to a visit")
        existing_proof = list(t["proof"] or [])
        supplementing_proof = (
            t["status"] == "done_claimed"
            and not any_satisfies(proof_type, existing_proof)
            and (
                proof_type == "photo"
                and bool(body.photos)
                or work is not None
                and (
                    proof_type == "staff_note"
                    and bool(submitted_note)
                    or proof_type == "reading"
                    and body.reading is not None
                )
            )
        )
        if t["status"] not in ("accepted", "blocked") and not supplementing_proof:
            raise ApiError(409, "bad_state", f"Ticket is {t['status']}")
        photos = await _uploaded_photos(tx, claims, body.photos)
        note = _clean_note(services, submitted_note, t, await _property_of(tx, t["unit_id"]))
        stamp = now.isoformat()
        items: list[dict[str, Any]] = []
        if photos:
            items.append({"kind": "photo", "urls": photos, "at": stamp, "by": claims.sub})
        if note:
            items.append(
                {
                    "kind": "staff_note",
                    "note": note,
                    "by_role": "vendor",
                    "by": claims.sub,
                    "at": stamp,
                }
            )
        reading: dict[str, Any] | None = None
        if body.reading is not None:
            handle = (t["brief"] or {}).get("handle")
            if proof_type == "reading":
                code = str(body.reading.get("code") or body.reading.get("value") or "").strip()
                match = False
                if handle and code:
                    result = await vault_store.confirm_by_reading(
                        tx,
                        services.vault,
                        handle,
                        code,
                        by=f"vendor:{vid}:{claims.sub}",
                        services=services,
                    )
                    match = result == "confirmed"
                # The value read on site is never stored, only whether it matched.
                items.append(
                    {
                        "kind": "reading",
                        "match": match,
                        "handle": handle,
                        "at": stamp,
                        "by": claims.sub,
                    }
                )
                reading = {"match": match}
            else:
                reading = {"given": True}
        proof = existing_proof + items
        note_body = {"note": note, "photos": photos, "reading": reading, "vendor_id": vid}
        if supplementing_proof:
            status = "done_claimed"
            result_body = dict(t["result"] or {})
            if proof_type == "photo":
                result_body["photos"] = photos
            elif proof_type == "staff_note":
                result_body["note"] = note
            elif reading is not None:
                result_body["reading"] = reading
            note_body["outcome"] = "proof_added"
        else:
            status = "done_claimed"
            result_body = {"note": note, "photos": photos, "done_at": stamp, "by": claims.sub}
            if reading is not None:
                result_body["reading"] = reading
            note_body["outcome"] = "done_claimed"
        try:
            row = await transition(
                tx, services, t, status, by=claims.sub, proof=proof, result=result_body
            )
        except TicketError as exc:
            raise _ticket_error(exc) from exc
        await add_update(tx, t["id"], by=claims.sub, kind="note", body=note_body, at=now)
        what = "done_claimed"
        if proof_type != "device_reading" and any_satisfies(proof_type, proof):
            row = await transition(tx, services, row, "proven", by=claims.sub)
            await add_update(
                tx,
                t["id"],
                by=claims.sub,
                kind="change",
                body={"outcome": "proven", "proof_type": proof_type, "vendor_id": vid},
                at=now,
            )
            what = "proven"
        elif reading is not None and reading.get("match") is False:
            what = "reading_mismatch"
        await notify_sessions(tx, services, row, what, by=claims.sub, extra={"vendor_id": vid})
        if work:
            await planning.finish(tx, services, row, work)
            tx.after_commit(lambda: planning.publish_change(services, [row["unit_id"]]))
    return jsonable({"id": ticket_id, "status": row["status"], "reading": reading})


# --------------------------------------------------------------------------- availability


@router.put("/vendor/availability")
async def vendor_availability(body: AvailabilityIn, claims: Who, services: Svc):
    vid = _vendor_id(claims)
    if claims.worker_id is not None:
        raise ApiError(403, "worker_cannot_change_hours", "Only the vendor changes its hours")
    hours = [h.model_dump(by_alias=True) for h in body.hours]
    for h in hours:
        if h["from"] == h["to"]:
            raise ApiError(422, "bad_hours", "'from' and 'to' are the same")
    async with services.db.tx() as tx:
        await planning.lock_calendar(tx)
        if await tx.get(vendors, vid) is None:
            raise not_found("vendor")
        current = await tx.all(
            tx.select(
                vendor_hours, vendor_hours.c.vendor_id == vid, vendor_hours.c.worker_id.is_(None)
            )
        )
        try:
            hours = store.check_listed_prices(current, hours)
        except store.StoreError as exc:
            raise _store_error(exc) from exc
        await store.replace_hours(tx, vid, hours)
        if body.max_parallel_jobs is not None:
            await tx.set(vendors, vid, max_parallel_jobs=body.max_parallel_jobs)
        await planning.calendar_change(
            tx, services, vid, "hours_changed", key=f"hours:{vid}:{services.now().isoformat()}"
        )
        return jsonable(await store.profile(tx, vid, services.now()))


@router.post("/vendor/time-off", status_code=201)
async def vendor_time_off_add(body: TimeOffIn, claims: Who, services: Svc):
    vid = _vendor_id(claims)
    worker = body.worker_id if body.worker_id is not None else claims.worker_id
    if claims.worker_id is not None and worker != claims.worker_id:
        raise ApiError(403, "not_your_worker", "A worker sets only their own time off")
    async with services.db.tx() as tx:
        await planning.lock_calendar(tx)
        if body.to <= body.from_:
            raise ApiError(422, "bad_period", "'to' must be after 'from'")
        existing = await tx.first(
            tx.select(
                vendor_time_off,
                vendor_time_off.c.vendor_id == vid,
                vendor_time_off.c.worker_id.is_not_distinct_from(worker),
                vendor_time_off.c.period == Range(body.from_, body.to, bounds="[)"),
                vendor_time_off.c.set_by == claims.sub,
            )
        )
        if existing:
            return jsonable({**store.time_off_out([existing])[0], "handed_back": []})
        try:
            row, handed = await store.add_time_off(
                tx,
                services,
                vid,
                body.from_,
                body.to,
                worker_id=worker,
                reason=body.reason,
                set_by=claims.sub,
            )
        except store.StoreError as exc:
            raise _store_error(exc) from exc
        await planning.calendar_change(
            tx,
            services,
            vid,
            "worker_unavailable",
            worker_id=worker,
            period=(body.from_, body.to),
            key=f"time-off:{row['id']}",
        )
    out = store.time_off_out([row])[0]
    return jsonable({**out, "handed_back": handed})


@router.delete("/vendor/time-off/{time_off_id}", status_code=204)
async def vendor_time_off_delete(time_off_id: int, claims: Who, services: Svc) -> Response:
    vid = _vendor_id(claims)
    async with services.db.tx() as tx:
        await planning.lock_calendar(tx)
        row = await tx.get(vendor_time_off, time_off_id)
        if row is None or row["vendor_id"] != vid:
            raise not_found("time off")
        if claims.worker_id is not None and row["worker_id"] != claims.worker_id:
            raise not_found("time off")
        await store.delete_time_off(tx, vid, time_off_id)
        await planning.calendar_change(
            tx,
            services,
            vid,
            "time_off_removed",
            worker_id=row["worker_id"],
            key=f"time-off-removed:{time_off_id}",
        )
    return Response(status_code=204)
