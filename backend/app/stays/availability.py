"""Which flats are free, and replacements for a stay in Arbio's order.

Reservations are not part of the ``one_hold_per_night`` constraint (the pack already
holds a double booking), so availability is this one place that reads live
reservations and active holds together (plan section 5).

Replacement order (HOW_WE_WORK section 10): same building and same type, same building
and equal or better, nearby and the same category, anywhere in the city. A replacement
must fit the same number of guests and beds and be free for every night of the stay.
"""

import math
from collections.abc import Iterable
from datetime import date, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import Range

from app.db.models import facts, holds, properties, reservations, units
from app.db.session import Row, Tx

BERLIN = ZoneInfo("Europe/Berlin")
LIVE = ("booked", "confirmed", "pre_checkin", "during_stay")
NEARBY_KM = 2.5
SLEEPS = {"single": 1, "twin": 1, "bunk": 2, "double": 2, "queen": 2, "king": 2, "sofa_bed": 2}
ORDER_REASONS = {
    1: "same building, same type",
    2: "same building, equal or better",
    3: "nearby, same category",
    4: "elsewhere in the city",
}


def nights(start: date, end: date) -> list[date]:
    return [start + timedelta(days=i) for i in range(max((end - start).days, 0))]


def night_range(start: date, end: date) -> Range:
    return Range(start, end, bounds="[)")


def today(services: Any) -> date:
    return services.now().astimezone(BERLIN).date()


def remaining_nights(rsv: Row | dict[str, Any], on: date) -> tuple[date, date]:
    """The nights of the stay still to come: all of them before arrival."""
    return max(rsv["arrival_date"], min(on, rsv["departure_date"])), rsv["departure_date"]


async def busy_nights(
    tx: Tx,
    unit_id: str,
    nights_from: date,
    nights_to: date,
    *,
    ignore_reservation_ids: Iterable[str] = (),
    ignore_hold_ids: Iterable[int] = (),
) -> dict[date, str]:
    """Night -> what takes it (a reservation id or ``hold:<id>``)."""
    if nights_to <= nights_from:
        return {}
    busy: dict[date, str] = {}
    where = [
        reservations.c.unit_id == unit_id,
        reservations.c.lifecycle_state.in_(LIVE),
        reservations.c.arrival_date < nights_to,
        reservations.c.departure_date > nights_from,
    ]
    skip_rsv = [r for r in ignore_reservation_ids if r]
    if skip_rsv:
        where.append(reservations.c.resource_id.notin_(skip_rsv))
    for r in await tx.all(tx.select(reservations, *where)):
        lo, hi = max(r["arrival_date"], nights_from), min(r["departure_date"], nights_to)
        for n in nights(lo, hi):
            busy.setdefault(n, r["resource_id"])
    hwhere = [
        holds.c.unit_id == unit_id,
        holds.c.status == "active",
        holds.c.nights.overlaps(night_range(nights_from, nights_to)),
    ]
    skip_holds = [h for h in ignore_hold_ids if h]
    if skip_holds:
        hwhere.append(holds.c.id.notin_(skip_holds))
    for h in await tx.all(tx.select(holds, *hwhere)):
        rng = h["nights"]
        lo = max(rng.lower or nights_from, nights_from)
        hi = min(rng.upper or nights_to, nights_to)
        for n in nights(lo, hi):
            busy.setdefault(n, f"hold:{h['id']}")
    return busy


async def is_free(
    tx: Tx,
    unit_id: str,
    nights_from: date,
    nights_to: date,
    *,
    ignore_reservation_ids: Iterable[str] = (),
    ignore_hold_ids: Iterable[int] = (),
) -> bool:
    """No live reservation and no active hold on any night in [from, to)."""
    busy = await busy_nights(
        tx,
        unit_id,
        nights_from,
        nights_to,
        ignore_reservation_ids=ignore_reservation_ids,
        ignore_hold_ids=ignore_hold_ids,
    )
    return not busy


def sleeps(unit: Row) -> int | None:
    beds = ((unit["raw"] or {}).get("profile") or {}).get("beds") or []
    if not beds:
        return None
    return sum(SLEEPS.get(b.get("type") or "", 1) for b in beds)


def fits(unit: Row, guests: int) -> bool:
    if (unit["max_occupancy"] or 0) < guests:
        return False
    capacity = sleeps(unit)
    return capacity is None or capacity >= guests


def _km(a: Row | None, b: Row | None) -> float | None:
    if not a or not b or a["lat"] is None or b["lat"] is None:
        return None
    lat1, lon1, lat2, lon2 = map(math.radians, (a["lat"], a["lon"], b["lat"], b["lon"]))
    h = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    )
    return 2 * 6371 * math.asin(math.sqrt(h))


def _equal_or_better(cand: Row, ref: Row) -> bool:
    return (cand["max_occupancy"] or 0) >= (ref["max_occupancy"] or 0) and (
        cand["bedrooms"] or 0
    ) >= (ref["bedrooms"] or 0)


def order_of(cand: Row, ref: Row, distance_km: float | None) -> int:
    same_building = bool(ref["building_id"]) and cand["building_id"] == ref["building_id"]
    same_type = (cand["unit_type"] or "") == (ref["unit_type"] or "")
    if same_building and same_type:
        return 1
    if same_building and _equal_or_better(cand, ref):
        return 2
    nearby = (bool(ref["property_id"]) and cand["property_id"] == ref["property_id"]) or (
        distance_km is not None and distance_km <= NEARBY_KM
    )
    if nearby and same_type:
        return 3
    return 4


def _longest_free_run(start: date, end: date, busy: dict[date, str]) -> tuple[date, date] | None:
    best: tuple[date, date] | None = None
    run_start: date | None = None
    for n in [*nights(start, end), end]:
        if n < end and n not in busy:
            run_start = run_start or n
            continue
        if run_start is not None:
            if best is None or (n - run_start) > (best[1] - best[0]):
                best = (run_start, n)
            run_start = None
    return best


async def _notes_for(tx: Tx, unit_ids: list[str]) -> dict[str, list[str]]:
    """Things a guest must be told about a flat: equipment out of order, unsettled codes."""
    rows = await tx.all(
        tx.select(
            facts,
            facts.c.subject.in_(unit_ids or [""]),
            sa.or_(
                facts.c.attribute.like("equipment:%"),
                sa.and_(facts.c.is_credential.is_(True), facts.c.status == "conflicting"),
            ),
        ).order_by(facts.c.id)
    )
    extra = {(r["subject"], r["attribute"]): r["value"] for r in rows}
    out: dict[str, list[str]] = {u: [] for u in unit_ids}
    for r in rows:
        attr = r["attribute"]
        if r["is_credential"] and r["status"] == "conflicting":
            out[r["subject"]].append(f"{attr.replace('_', ' ')} is unsettled (sources disagree)")
            continue
        if attr.endswith(":note") or (r["value"] or "").lower() != "out_of_order":
            continue
        name = attr.split(":", 1)[1].replace("_", " ").capitalize()
        note = extra.get((r["subject"], f"{attr}:note"))
        out[r["subject"]].append(f"{name} out of order" + (f": {note}" if note else ""))
    return out


async def _next_arrival(
    tx: Tx, unit_id: str, after: date, ignore: Iterable[str] = ()
) -> date | None:
    where = [
        reservations.c.unit_id == unit_id,
        reservations.c.lifecycle_state.in_(LIVE),
        reservations.c.arrival_date >= after,
    ]
    skip = [r for r in ignore if r]
    if skip:
        where.append(reservations.c.resource_id.notin_(skip))
    stmt = tx.select_cols(reservations, sa.func.min(reservations.c.arrival_date)).where(*where)
    return await tx.scalar(stmt)


async def find_availability(
    tx: Tx,
    services: Any,
    *,
    reservation_id: str | None = None,
    unit_id: str | None = None,
    nights_from: date | None = None,
    nights_to: date | None = None,
    guests: int | None = None,
    exclude_unit_ids: Iterable[str] = (),
) -> list[dict[str, Any]]:
    """Replacement flats for a stay (or a unit and nights), free and fitting ones first.

    With a reservation the nights are always the whole (remaining) stay: a replacement
    must cover every night. Holds placed for that reservation do not count as taken.
    """
    rsv = None
    if reservation_id:
        rsv = await tx.get(reservations, reservation_id)
        if rsv is None:
            raise ValueError(f"Unknown reservation {reservation_id}")
        unit_id = rsv["unit_id"]
        nights_from, nights_to = remaining_nights(rsv, today(services))
        guests = guests or rsv["num_guests"] or 1
    if not unit_id or not nights_from or not nights_to:
        raise ValueError("Give a reservation_id, or a unit_id with nights_from and nights_to")
    if nights_to <= nights_from:
        raise ValueError("nights_to must be after nights_from")
    guests = guests or 1
    ref = await tx.get(units, unit_id)
    if ref is None:
        raise ValueError(f"Unknown unit {unit_id}")
    excluded = {unit_id, *exclude_unit_ids}
    where = [units.c.resource_id.notin_(list(excluded))]
    if ref["city"]:
        where.append(units.c.city == ref["city"])
    candidates = await tx.all(tx.select(units, *where).order_by(units.c.name))
    props = {p["resource_id"]: p for p in await tx.all(tx.select(properties))}
    own_holds: list[int] = []
    if reservation_id:
        own_holds = list(
            await tx.scalars(
                tx.select_cols(holds, holds.c.id).where(
                    holds.c.for_reservation == reservation_id, holds.c.status == "active"
                )
            )
        )
    notes = await _notes_for(tx, [c["resource_id"] for c in candidates])
    out = []
    for c in candidates:
        busy = await busy_nights(
            tx,
            c["resource_id"],
            nights_from,
            nights_to,
            ignore_reservation_ids=[reservation_id] if reservation_id else [],
            ignore_hold_ids=own_holds,
        )
        free = not busy
        run = (nights_from, nights_to) if free else _longest_free_run(nights_from, nights_to, busy)
        distance = _km(props.get(ref["property_id"]), props.get(c["property_id"]))
        order = order_of(c, ref, distance)
        fit = fits(c, guests)
        cnotes = list(notes.get(c["resource_id"], []))
        if (c["unit_type"] or "") != (ref["unit_type"] or ""):
            cnotes.append(
                f"{(c['unit_type'] or 'flat').capitalize()} instead of {ref['unit_type']}"
            )
        if not _equal_or_better(c, ref):
            cnotes.append(
                f"Smaller than the booked flat: sleeps {c['max_occupancy']}, "
                f"{c['bedrooms'] or 0} bedrooms (booked: {ref['max_occupancy']}, "
                f"{ref['bedrooms'] or 0})"
            )
        if not fit:
            cnotes.append(f"Does not fit {guests} guests")
        nxt = await _next_arrival(tx, c["resource_id"], nights_to, [reservation_id or ""])
        if free and nxt and (nxt - nights_to).days <= 2:
            cnotes.append(f"Free until {nxt.isoformat()}, when the next guest arrives")
        if not free:
            taken = sorted(busy)
            cnotes.append(f"Taken on {', '.join(n.isoformat() for n in taken)}")
        out.append(
            {
                "unit_id": c["resource_id"],
                "unit_name": c["name"],
                "order": order,
                "order_reason": ORDER_REASONS[order],
                "fits_guests": fit,
                "free": free,
                "free_nights": f"{run[0].isoformat()}..{run[1].isoformat()}" if run else None,
                "nights_needed": f"{nights_from.isoformat()}..{nights_to.isoformat()}",
                "guests": guests,
                "unit_type": c["unit_type"],
                "max_occupancy": c["max_occupancy"],
                "bedrooms": c["bedrooms"],
                "building_id": c["building_id"],
                "property_id": c["property_id"],
                "distance_km": round(distance, 1) if distance is not None else None,
                "next_arrival": nxt.isoformat() if nxt else None,
                "notes": cnotes,
            }
        )
    out.sort(key=lambda x: (not (x["free"] and x["fits_guests"]), x["order"], x["unit_name"]))
    return out
