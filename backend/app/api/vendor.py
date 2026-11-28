"""Vendor dashboard (plan section 24.4, role ``vendor``).

A vendor sees only tickets whose owner is its ``vendor_id``; a worker sees the ones
assigned to them or to nobody. Briefs are built from ``tickets.brief`` and the flat's
name, address and floor, never from the stay: no guest surname and no complaint
history, and every text that goes out is scrubbed of the surnames of the flat's guests.
Every action writes a ``ticket_updates`` row and emits a ``ticket_update`` event, so
the agent re-plans.
"""

import re
from datetime import UTC, date, datetime, time, timedelta
from typing import Annotated, Any, Literal

import sqlalchemy as sa
from fastapi import APIRouter, Depends, Query, Response
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from app.api.deps import ApiError, get_services, jsonable, page
from app.db.models import (
    OPEN_TICKET_STATUSES,
    properties,
    reservations,
    ticket_updates,
    tickets,
    units,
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


class AcceptIn(BaseModel):
    planned_at: AwareDatetime | None = None
    worker_id: int | None = None


class DeclineIn(BaseModel):
    reason: str = Field(min_length=1, max_length=2000)


class UpdateIn(BaseModel):
    note: str | None = Field(default=None, max_length=4000)
    blocked_on: str | None = None
    eta: AwareDatetime | None = None
    cost_estimate_eur: float | None = Field(default=None, ge=0)
    photos: list[str] = []


class DoneIn(BaseModel):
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
    return [_scrub(_summary(r, info), names) for r in rows]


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
    if t["status"] not in ("accepted", "blocked"):
        return None, "Access details are shown once you have accepted the job."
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
    _vendor_id(claims)
    now = services.now()
    async with services.db.tx() as tx:
        t = await _ticket(tx, claims, ticket_id)
        info = (await _units(tx, [t["unit_id"]])).get(t["unit_id"] or "", {})
        changes = await _changes(tx, t, t["seen_by_owner_at"], claims)
        how, why = await _how_to_get_in(tx, services, t, info, now)
        await tx.execute(tx.update(tickets, tickets.c.id == t["id"]).values(seen_by_owner_at=now))
        names = await _guest_names(tx, [t])
    brief = t["brief"] or {}
    out = _scrub(
        {
            "id": t["id"],
            "title": t["title"],
            "trade": t["trade"],
            "body": brief.get("body"),
            "checklist": brief.get("checklist") or [],
            "notes": brief.get("notes"),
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
        t = await _ticket(tx, claims, ticket_id, lock=True)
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
        mine = claims.worker_id is None or row["worker_id"] in (None, claims.worker_id)
        if row["status"] not in ("offered", "open") or not mine:
            if not mine and row["status"] not in ("accepted", "blocked", "done_claimed"):
                raise not_found("ticket")
            code = "already_accepted" if row["status"] in ("accepted", "blocked") else "bad_state"
            raise ApiError(409, code, f"Ticket is {row['status']}")
        worker = body.worker_id if body.worker_id is not None else claims.worker_id
        if claims.worker_id is not None and worker != claims.worker_id:
            raise ApiError(403, "not_your_worker", "A worker accepts only for themselves")
        if worker is not None:
            w = await tx.get(vendor_workers, worker)
            if w is None or w["vendor_id"] != vid:
                raise ApiError(422, "unknown_worker", "No such worker for this vendor")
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


@router.post("/vendor/tickets/{ticket_id}/decline")
async def vendor_decline(ticket_id: int, body: DeclineIn, claims: Who, services: Svc):
    vid = _vendor_id(claims)
    now = services.now()
    async with services.db.tx() as tx:
        t = await _ticket(tx, claims, ticket_id, lock=True)
        if t["status"] not in ("offered", "open", "accepted"):
            raise ApiError(409, "bad_state", f"Ticket is {t['status']}")
        team = await store.pm_team_for_unit(tx, services, t["unit_id"])
        reason = _clean_note(services, body.reason, t, await _property_of(tx, t["unit_id"]))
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


@router.post("/vendor/tickets/{ticket_id}/update")
async def vendor_update(ticket_id: int, body: UpdateIn, claims: Who, services: Svc):
    vid = _vendor_id(claims)
    now = services.now()
    async with services.db.tx() as tx:
        t = await _ticket(tx, claims, ticket_id, lock=True)
        if t["status"] not in ("accepted", "blocked", "on_hold"):
            raise ApiError(409, "bad_state", f"Ticket is {t['status']}")
        vendor = await tx.get(vendors, vid)
        note = _clean_note(services, body.note, t, await _property_of(tx, t["unit_id"]))
        ceiling = float(t["budget_ceiling_eur"]) if t["budget_ceiling_eur"] is not None else None
        estimate = body.cost_estimate_eur
        over = estimate is not None and ceiling is not None and estimate > ceiling
        fields: dict[str, Any] = {}
        if estimate is not None:
            fields["cost_estimate_eur"] = estimate
        decision_id = None
        if over:
            status, kind, what = "on_hold", "estimate", "estimate_above_ceiling"
        elif body.blocked_on:
            status, kind, what = "blocked", "blocked", "blocked"
        else:
            status = t["status"]
            kind = "estimate" if estimate is not None else ("photo" if body.photos else "note")
            what = kind
        try:
            row = await transition(tx, services, t, status, by=claims.sub, **fields)
        except TicketError as exc:
            raise _ticket_error(exc) from exc
        if over:
            team = await store.pm_team_for_unit(tx, services, t["unit_id"])
            dec = await decisions.request(
                tx,
                services,
                kind="choice",
                title=f"Estimate above budget: {t['title']}",
                approver_type="team",
                approver_ref=team,
                question=f"{vendor['name']} estimates {estimate:.0f} EUR, above the ceiling of "
                f"{ceiling:.0f} EUR. Go ahead?",
                why="An estimate above the ticket's ceiling stops the work until a person decides.",
                options=[
                    {
                        "id": "go_ahead",
                        "label": f"Go ahead at up to {estimate:.0f} EUR",
                        "cost": f"{estimate:.0f} EUR",
                        "amount_eur": estimate,
                    },
                    {
                        "id": "stop",
                        "label": f"Stop; keep the ceiling of {ceiling:.0f} EUR",
                        "cost": "no extra cost",
                        "amount_eur": None,
                    },
                ],
                amount_eur=estimate,
                case_ids=list(t["case_ids"] or ([t["case_id"]] if t["case_id"] else [])),
                fault_id=t["fault_id"],
                need_id=t["need_id"],
                reservation_id=t["reservation_id"],
                unit_id=t["unit_id"],
                extra={
                    "for_ticket_id": t["id"],
                    "vendor_id": vid,
                    "estimate_eur": estimate,
                    "ceiling_eur": ceiling,
                },
            )
            decision_id = dec["id"]
        await add_update(
            tx,
            t["id"],
            by=claims.sub,
            kind=kind,
            body={
                "note": note,
                "blocked_on": body.blocked_on,
                "eta": body.eta.isoformat() if body.eta else None,
                "cost_estimate_eur": estimate,
                "photos": body.photos,
                "vendor_id": vid,
                "decision_ticket_id": decision_id,
            },
            at=now,
        )
        # Code reaction (section 17): blocked or new ETA updates linked fault, flags
        # threatened promises, wakes linked cases, and re-ranks them.
        if body.blocked_on or body.eta:
            from app.db.models import promises as promises_tbl
            from app.faults import service as fault_service
            from app.ranking.score import rank_linked, rank_ticket

            if row["fault_id"] and body.eta:
                await fault_service.set_eta(
                    tx,
                    services,
                    row["fault_id"],
                    eta_at=body.eta,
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
                    if body.blocked_on or (body.eta and pr["due_at"] and pr["due_at"] < body.eta):
                        await tx.set(promises_tbl, pr["id"], status="renegotiated")
                for cid in linked_cids:
                    await rank_linked(tx, services, case_id=cid)
            await rank_ticket(tx, services, row["id"])
        await notify_sessions(
            tx,
            services,
            row,
            what,
            by=claims.sub,
            extra={"vendor_id": vid, "decision_ticket_id": decision_id},
        )
    return jsonable({"id": ticket_id, "status": row["status"], "decision_ticket_id": decision_id})


@router.post("/vendor/tickets/{ticket_id}/done")
async def vendor_done(ticket_id: int, body: DoneIn, claims: Who, services: Svc):
    vid = _vendor_id(claims)
    now = services.now()
    async with services.db.tx() as tx:
        t = await _ticket(tx, claims, ticket_id, lock=True)
        if t["status"] not in ("accepted", "blocked"):
            raise ApiError(409, "bad_state", f"Ticket is {t['status']}")
        note = _clean_note(services, body.note, t, await _property_of(tx, t["unit_id"]))
        stamp = now.isoformat()
        items: list[dict[str, Any]] = []
        if body.photos:
            items.append({"kind": "photo", "urls": body.photos, "at": stamp, "by": claims.sub})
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
            if t["proof_type"] == "reading":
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
        proof = list(t["proof"] or []) + items
        result_body = {"note": note, "photos": body.photos, "done_at": stamp, "by": claims.sub}
        if reading is not None:
            result_body["reading"] = reading
        try:
            row = await transition(
                tx, services, t, "done_claimed", by=claims.sub, proof=proof, result=result_body
            )
        except TicketError as exc:
            raise _ticket_error(exc) from exc
        await add_update(
            tx,
            t["id"],
            by=claims.sub,
            kind="note",
            body={
                "note": note,
                "photos": body.photos,
                "reading": reading,
                "outcome": "done_claimed",
                "vendor_id": vid,
            },
            at=now,
        )
        what = "done_claimed"
        if t["proof_type"] != "device_reading" and any_satisfies(t["proof_type"], proof):
            row = await transition(tx, services, row, "proven", by=claims.sub)
            await add_update(
                tx,
                t["id"],
                by=claims.sub,
                kind="change",
                body={"outcome": "proven", "proof_type": t["proof_type"], "vendor_id": vid},
                at=now,
            )
            what = "proven"
        elif reading is not None and reading.get("match") is False:
            what = "reading_mismatch"
        await notify_sessions(tx, services, row, what, by=claims.sub, extra={"vendor_id": vid})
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
        return jsonable(await store.profile(tx, vid, services.now()))


@router.post("/vendor/time-off", status_code=201)
async def vendor_time_off_add(body: TimeOffIn, claims: Who, services: Svc):
    vid = _vendor_id(claims)
    worker = body.worker_id if body.worker_id is not None else claims.worker_id
    if claims.worker_id is not None and worker != claims.worker_id:
        raise ApiError(403, "not_your_worker", "A worker sets only their own time off")
    async with services.db.tx() as tx:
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
    out = store.time_off_out([row])[0]
    return jsonable({**out, "handed_back": handed})


@router.delete("/vendor/time-off/{time_off_id}", status_code=204)
async def vendor_time_off_delete(time_off_id: int, claims: Who, services: Svc) -> Response:
    vid = _vendor_id(claims)
    async with services.db.tx() as tx:
        row = await tx.get(vendor_time_off, time_off_id)
        if row is None or row["vendor_id"] != vid:
            raise not_found("time off")
        if claims.worker_id is not None and row["worker_id"] != claims.worker_id:
            raise not_found("time off")
        await store.delete_time_off(tx, vid, time_off_id)
    return Response(status_code=204)
