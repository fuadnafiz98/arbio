"""Read tools: no gate, several may run in parallel (plan section 10).

Anything that can change (availability, lock state, ticket status, who is on shift) is
read live here before it is used. Credentials appear only as handles.
"""

from datetime import date, datetime
from typing import Any

import sqlalchemy as sa
from pydantic import BaseModel, Field

from app.db.models import (
    OPEN_TICKET_STATUSES,
    faults,
    locks,
    reservations,
    tickets,
    units,
    vendors,
)
from app.db.session import Tx
from app.facts import store as fact_store
from app.retrieval import precedents as precedent_store
from app.retrieval.resolve import resolve_unit
from app.retrieval.search import search
from app.tools.registry import ToolCtx, ToolError, registry


def _iso(v: Any) -> Any:
    return v.isoformat() if isinstance(v, datetime | date) else v


def _unit_of(ctx: ToolCtx, unit_id: str | None) -> str | None:
    if unit_id:
        return unit_id
    if ctx.case and ctx.case["unit_id"]:
        return ctx.case["unit_id"]
    if ctx.fault and ctx.fault["scope"] == "unit":
        return ctx.fault["scope_id"]
    return None


class GetStay(BaseModel):
    reservation_id: str | None = Field(None, description="Defaults to this case's stay")


@registry.register(
    "get_stay",
    GetStay,
    description="The stay of this case: guest first name, dates, flat, payment and verification state.",
    group="reads",
)
async def get_stay(ctx: ToolCtx, tx: Tx, args: GetStay) -> dict[str, Any]:
    rid = args.reservation_id or (ctx.case["reservation_id"] if ctx.case else None)
    if not rid:
        raise ToolError("This case has no stay (unlinked sender)")
    if ctx.case and ctx.case["reservation_id"] and rid != ctx.case["reservation_id"]:
        raise ToolError("Only this case's own stay can be read")
    if ctx.fault and not ctx.case:
        from app.db.models import impacts

        ok = await tx.first(
            tx.select(
                impacts, impacts.c.fault_id == ctx.fault["id"], impacts.c.reservation_id == rid
            )
        )
        if not ok:
            raise ToolError("Not a stay affected by this fault")
    r = await tx.get(reservations, rid)
    if not r:
        raise ToolError("Unknown reservation")
    unit = await tx.get(units, r["unit_id"])
    out = {
        "reservation_id": rid,
        "guest_first_name": r["guest_first_name"],
        "unit_id": r["unit_id"],
        "unit_name": unit["name"] if unit else None,
        "arrival": _iso(r["arrival_date"]),
        "departure": _iso(r["departure_date"]),
        "check_in_time": r["check_in_time"],
        "check_out_time": r["check_out_time"],
        "lifecycle_state": r["lifecycle_state"],
        "payment_state": r["payment_state"],
        "identity_verified_at_booking": r["identity_verified"],
        "guests": r["num_guests"],
        "language": r["language"],
        "channel": r["channel"],
        "total_price": float(r["total_price"]) if r["total_price"] is not None else None,
        "nightly_rate": (r["raw"].get("pricing") or {}).get("nightlyRate"),
        "nights": (r["departure_date"] - r["arrival_date"]).days,
        "estimated_arrival": ((r["raw"].get("guest") or {}).get("trip") or {}).get(
            "estimatedArrivalTime"
        ),
        "guest_notes": (r["raw"].get("operationalData") or {}).get("guestNotes"),
    }
    if ctx.fault and not ctx.case:
        out.pop("total_price", None)
    v = await fact_store.get_fact(tx, rid, "guest_verified")
    out["verified_now"] = bool(v and v["value"] == "passed")
    return out


class GetUnit(BaseModel):
    unit_id: str | None = None


@registry.register(
    "get_unit",
    GetUnit,
    description="The flat with inherited building, property and city data: address, equipment status, check-in steps, notes.",
    group="reads",
)
async def get_unit(ctx: ToolCtx, tx: Tx, args: GetUnit) -> dict[str, Any]:
    uid = _unit_of(ctx, args.unit_id)
    if not uid:
        raise ToolError("No unit given")
    out = await resolve_unit(tx, uid)
    if not out:
        raise ToolError("Unknown unit")
    return out


class FindAvailability(BaseModel):
    reservation_id: str | None = Field(None, description="Find replacements for this whole stay")
    unit_id: str | None = None
    nights_from: date | None = None
    nights_to: date | None = None
    guests: int | None = None
    exclude_unit_ids: list[str] = []


@registry.register(
    "find_availability",
    FindAvailability,
    description="Replacement flats in Arbio's order (same building first) that are free for every night of the stay and fit the guests.",
    group="reads",
)
async def find_availability(ctx: ToolCtx, tx: Tx, args: FindAvailability) -> dict[str, Any]:
    from app.stays.availability import find_availability as find

    try:
        items = await find(
            tx,
            ctx.services,
            reservation_id=args.reservation_id,
            unit_id=args.unit_id,
            nights_from=args.nights_from,
            nights_to=args.nights_to,
            guests=args.guests,
            exclude_unit_ids=args.exclude_unit_ids,
        )
    except ValueError as exc:
        raise ToolError(str(exc)) from exc
    return {"candidates": items}


class GetLockState(BaseModel):
    unit_id: str | None = None


@registry.register(
    "get_lock_state",
    GetLockState,
    description="Live state of the locks on the way into the flat: status, battery, last seen.",
    group="reads",
)
async def get_lock_state(ctx: ToolCtx, tx: Tx, args: GetLockState) -> dict[str, Any]:
    uid = _unit_of(ctx, args.unit_id)
    unit = await tx.get(units, uid) if uid else None
    if not unit:
        raise ToolError("No unit given")
    scope = [uid, unit["building_id"], unit["property_id"]]
    rows = await tx.all(tx.select(locks, locks.c.scope_id.in_([s for s in scope if s])))
    return {
        "locks": [
            {
                "lock_id": r["resource_id"],
                "name": r["name"],
                "where": r["scope_type"],
                "status": r["status"],
                "battery": r["battery"],
                "lock_state": r["lock_state"],
                "last_seen_at": _iso(r["last_seen_at"]),
                "battery_powered": r["provider"] == "vendor_b",
            }
            for r in rows
        ]
    }


class GetJobs(BaseModel):
    unit_id: str | None = None
    include_done: bool = False


@registry.register(
    "get_jobs",
    GetJobs,
    description="Tickets and jobs on the flat (open, and recent finished ones), with owner, status and goal key.",
    group="reads",
)
async def get_jobs(ctx: ToolCtx, tx: Tx, args: GetJobs) -> dict[str, Any]:
    uid = _unit_of(ctx, args.unit_id)
    if not uid:
        raise ToolError("No unit given")
    stmt = tx.select(tickets, tickets.c.unit_id == uid)
    if not args.include_done:
        stmt = stmt.where(tickets.c.status.in_(OPEN_TICKET_STATUSES))
    rows = await tx.all(stmt.order_by(tickets.c.planned_at.nulls_last(), tickets.c.id).limit(30))
    vnames = {v["id"]: v["name"] for v in await tx.all(tx.select(vendors))}
    return {
        "jobs": [
            {
                "ticket_id": r["id"],
                "type": r["type"],
                "title": r["title"],
                "status": r["status"],
                "owner": vnames.get(int(r["owner_ref"]))
                if r["owner_type"] == "vendor" and r["owner_ref"].isdigit()
                else r["owner_ref"],
                "owner_type": r["owner_type"],
                "planned_at": _iso(r["planned_at"]),
                "goal_key": r["goal_key"],
                "notes": (r["brief"] or {}).get("notes") or (r["result"] or {}).get("note"),
                "reservation_id": r["reservation_id"]
                if ctx.case and r["reservation_id"] == ctx.case["reservation_id"]
                else None,
            }
            for r in rows
        ]
    }


class FindVendors(BaseModel):
    trade: str
    skills: list[str] = []
    unit_id: str | None = None
    window_from: datetime | None = None
    window_to: datetime | None = None
    exclude_vendor_ids: list[int] = []


@registry.register(
    "find_vendors",
    FindVendors,
    description="Ranked vendors for a trade, a flat and a time window, with availability, price and reasons; gaps when nobody fits.",
    group="reads",
)
async def find_vendors(ctx: ToolCtx, tx: Tx, args: FindVendors) -> dict[str, Any]:
    from datetime import timedelta

    from app.vendors.match import find_vendors as match

    uid = _unit_of(ctx, args.unit_id)
    if not uid:
        raise ToolError("No unit given")
    start = args.window_from or ctx.now()
    end = args.window_to or start + timedelta(hours=10)
    return await match(
        tx,
        ctx.services,
        trade=args.trade,
        skills=args.skills,
        unit_id=uid,
        window_from=start,
        window_to=end,
        exclude_vendor_ids=args.exclude_vendor_ids,
    )


class GetVendor(BaseModel):
    vendor_id: int


@registry.register(
    "get_vendor",
    GetVendor,
    description="One vendor's record: trades, areas, hours, contacts (names only), track record.",
    group="reads",
)
async def get_vendor(ctx: ToolCtx, tx: Tx, args: GetVendor) -> dict[str, Any]:
    v = await tx.get(vendors, args.vendor_id)
    if not v:
        raise ToolError("Unknown vendor")
    stats: dict[str, Any] = {}
    try:
        from app.vendors.stats import stats as vendor_stats

        stats = await vendor_stats(tx, args.vendor_id)
    except ImportError:
        pass
    return {
        "vendor_id": v["id"],
        "name": v["name"],
        "internal": v["internal"],
        "status": v["status"],
        "languages": v["languages"],
        "hours_text": v["hours_text"],
        "notes": v["notes"],
        "stats": stats,
    }


class GetFacts(BaseModel):
    subject: str | None = Field(
        None,
        description="unit, building, property, city or reservation id; defaults to the flat and its layers",
    )
    attributes: list[str] = []


@registry.register(
    "get_facts",
    GetFacts,
    description="Facts with their status (confirmed, conflicting, claimed, unknown) and sources. Credentials appear as handles.",
    group="reads",
)
async def get_facts(ctx: ToolCtx, tx: Tx, args: GetFacts) -> dict[str, Any]:
    subjects = [args.subject] if args.subject else []
    if not subjects:
        uid = _unit_of(ctx, None)
        if uid:
            unit = await tx.get(units, uid)
            subjects = (
                [s for s in (uid, unit["building_id"], unit["property_id"], unit["city_id"]) if s]
                if unit
                else [uid]
            )
        if ctx.case and ctx.case["reservation_id"]:
            subjects.append(ctx.case["reservation_id"])
        if ctx.fault:
            subjects.append(f"fault:{ctx.fault['id']}")
    rows = await fact_store.facts_for(tx, subjects)
    if args.attributes:
        rows = [
            r
            for r in rows
            if r["attribute"] in args.attributes
            or any(r["attribute"].startswith(a) for a in args.attributes)
        ]
        found = {r["attribute"] for r in rows}
        rows += [
            {
                "subject": subjects[0] if subjects else None,
                "attribute": a,
                "value": None,
                "status": "unknown",
                "sources": [],
            }
            for a in args.attributes
            if a not in found and not any(f.startswith(a) for f in found)
        ]
    return {"facts": rows}


class SearchKnowledge(BaseModel):
    query: str
    unit_id: str | None = None


@registry.register(
    "search_knowledge",
    SearchKnowledge,
    description="Search knowledge entries, notes, FAQs, job notes and emails scoped to this flat, its building, property and city. Results are leads with source and date.",
    group="reads",
)
async def search_knowledge(ctx: ToolCtx, tx: Tx, args: SearchKnowledge) -> dict[str, Any]:
    items = await search(tx, args.query, unit_id=_unit_of(ctx, args.unit_id))
    ctx.context_items += [{"source_ref": i["source_ref"], "kind": i["source_type"]} for i in items]
    return {"results": items}


class GetPrecedents(BaseModel):
    situation_type: str | None = None
    unit_id: str | None = None
    fault_family: str | None = None


@registry.register(
    "get_precedents",
    GetPrecedents,
    description="Up to three similar past cases with what was done, compensation and outcome.",
    group="reads",
)
async def get_precedents(ctx: ToolCtx, tx: Tx, args: GetPrecedents) -> dict[str, Any]:
    items = await precedent_store.top(
        tx,
        args.situation_type or ctx.situation_type,
        unit_id=_unit_of(ctx, args.unit_id),
        family=args.fault_family,
    )
    ctx.context_items += [{"source_ref": i["source_ref"], "kind": "precedent"} for i in items]
    return {"precedents": items}


class GetGuestHistory(BaseModel):
    reservation_id: str | None = None


@registry.register(
    "get_guest_history",
    GetGuestHistory,
    description="This guest's own stays and the conversation so far. Never another guest's.",
    group="reads",
)
async def get_guest_history(ctx: ToolCtx, tx: Tx, args: GetGuestHistory) -> dict[str, Any]:
    rid = args.reservation_id or (ctx.case["reservation_id"] if ctx.case else None)
    if not rid or (ctx.case and rid != ctx.case["reservation_id"]):
        raise ToolError("Only this case's guest")
    r = await tx.get(reservations, rid)
    if not r:
        raise ToolError("Unknown reservation")
    same = sa.or_(
        sa.and_(
            reservations.c.guest_email.isnot(None), reservations.c.guest_email == r["guest_email"]
        ),
        sa.and_(
            reservations.c.guest_phone.isnot(None), reservations.c.guest_phone == r["guest_phone"]
        ),
    )
    stays = await tx.all(tx.select(reservations, same).order_by(reservations.c.arrival_date))
    from app.messages.store import guest_thread

    thread = await guest_thread(tx, rid)
    return {
        "stays": [
            {
                "reservation_id": s["resource_id"],
                "unit_id": s["unit_id"],
                "arrival": _iso(s["arrival_date"]),
                "departure": _iso(s["departure_date"]),
                "state": s["lifecycle_state"],
            }
            for s in stays
        ],
        "messages": [
            {
                "at": _iso(m["at"]),
                "direction": m["direction"],
                "sender_type": m["sender_type"],
                "sender": m["sender_name"] if m["direction"] == "out" else "guest",
                "text": m["text"],
            }
            for m in thread[-30:]
        ],
    }


class ReadSession(BaseModel):
    from_seq: int = 1
    to_seq: int | None = None


@registry.register(
    "read_session",
    ReadSession,
    description="Fetch older turns of this session verbatim.",
    group="reads",
)
async def read_session(ctx: ToolCtx, tx: Tx, args: ReadSession) -> dict[str, Any]:
    from app.agent.session import transcript

    rows = await transcript(
        tx, ctx.session_id, after_seq=args.from_seq - 1, upto_seq=args.to_seq, limit=100
    )
    return {
        "turns": [
            {"seq": r["seq"], "role": r["role"], "tool": r["tool"], "text": r["text"]} for r in rows
        ]
    }


class LookUpOutside(BaseModel):
    query: str
    near: str | None = Field(None, description="An address or area to search near")


@registry.register(
    "look_up_outside",
    LookUpOutside,
    description="Search the web (Tavily) for general know-how or a place. Results are claimed facts with their URL, never policy.",
    group="reads",
)
async def look_up_outside(ctx: ToolCtx, tx: Tx, args: LookUpOutside) -> dict[str, Any]:
    from app.integrations.tavily import lookup

    results = await lookup(ctx.services, args.query, near=args.near)
    for r in results[:3]:
        await fact_store.add_source(
            tx,
            subject=f"web:{(ctx.case or ctx.fault or {}).get('id', 0)}",
            attribute=args.query[:80],
            value=r.get("title"),
            source_type="web",
            source_ref=r.get("url") or "web",
            source_at=ctx.now(),
            note=(r.get("content") or "")[:300],
        )
    return {"status": "claimed", "results": results}


async def open_faults_near(tx: Tx, unit_id: str) -> list[dict[str, Any]]:
    unit = await tx.get(units, unit_id)
    if not unit:
        return []
    rows = await tx.all(
        tx.select(
            faults,
            faults.c.status == "open",
            faults.c.scope_id.in_(
                [s for s in (unit_id, unit["building_id"], unit["property_id"]) if s]
            ),
        )
    )
    return [
        {
            "fault_id": f["id"],
            "kind": f["kind"],
            "scope": f["scope"],
            "symptom": f["symptom"],
            "owner_party": f["owner_party"],
            "owner_team": f["owner_team"],
            "eta_at": _iso(f["eta_at"]),
            "eta_status": f["eta_status"],
            "effective_from": _iso(f["effective_from"]),
            "source_ref": f["source_ref"],
        }
        for f in rows
    ]


async def last_guest_messages(tx: Tx, reservation_id: str, n: int = 5) -> list[dict[str, Any]]:
    from app.messages.store import guest_thread

    rows = [m for m in await guest_thread(tx, reservation_id)]
    return [
        {
            "at": _iso(m["at"]),
            "direction": m["direction"],
            "text": m["text"],
            "sender_type": m["sender_type"],
        }
        for m in rows[-n:]
    ]


__all__ = ["open_faults_near", "last_guest_messages"]
