"""``booking_overlap``: two live stays on one unit with overlapping nights, any horizon.

Arbio's own daily check counts only overlaps where both guests paid (HOW_WE_WORK 10),
so those rank first; an unpaid overlap is still reported, lower.
"""

from datetime import date, datetime
from typing import Any

from app.db.models import holds, reservations
from app.events.envelope import internal
from app.events.queue import enqueue
from app.scheduler.handlers.base import (
    BERLIN,
    LIVE,
    add_finding,
    arrival_at,
    emit_finding,
    nights_between,
    result,
    short_dates,
    unit_rows,
)

_EPOCH = datetime(1970, 1, 1, tzinfo=BERLIN)


def _age_key(r: Any) -> tuple[datetime, str]:
    return (r["created_at"] or _EPOCH, r["resource_id"])


async def run(services: Any, task: Any) -> dict[str, Any]:
    events = found = 0
    async with services.db.tx() as tx:
        units = await unit_rows(tx)
        rows = await tx.all(
            tx.select(reservations, reservations.c.lifecycle_state.in_(LIVE)).order_by(
                reservations.c.unit_id, reservations.c.arrival_date
            )
        )
        by_unit: dict[str, list[Any]] = {}
        for r in rows:
            by_unit.setdefault(r["unit_id"], []).append(r)
        for unit_id, stays in by_unit.items():
            for i, a in enumerate(stays):
                for b in stays[i + 1 :]:
                    if b["arrival_date"] >= a["departure_date"]:
                        break  # sorted by arrival: no later stay overlaps ``a``
                    lo = max(a["arrival_date"], b["arrival_date"])
                    hi = min(a["departure_date"], b["departure_date"])
                    nights = nights_between(lo, hi)
                    if not nights:
                        continue
                    older, newer = sorted((a, b), key=_age_key)
                    both_paid = a["payment_state"] == "paid" and b["payment_state"] == "paid"
                    unit = units.get(unit_id)
                    summary = _summary(unit["name"] if unit else unit_id, older, newer, nights)
                    summary += ", both paid" if both_paid else ", not both paid"
                    finding = await add_finding(
                        tx,
                        services,
                        task,
                        check="booking_overlap",
                        dedupe_key=(
                            f"booking_overlap:{older['resource_id']}:{newer['resource_id']}"
                        ),
                        summary=summary,
                        situation_type="double_booking_move",
                        subject_ref=unit_id,
                        proof=[older["resource_id"], newer["resource_id"]],
                        affected_stays=[older["resource_id"], newer["resource_id"]],
                        deadline_at=arrival_at(b),  # the later arrival meets the other stay
                        city=unit["city"] if unit else None,
                        property_id=unit["property_id"] if unit else None,
                        severity=90 if both_paid else 60,
                    )
                    if finding is None:
                        continue
                    found += 1
                    refs = {
                        "unit_id": unit_id,
                        "reservation_ids": [older["resource_id"], newer["resource_id"]],
                        "nights": [n.isoformat() for n in nights],
                        "both_paid": both_paid,
                        "situation_type": "double_booking_move",
                    }
                    events += await emit_finding(tx, services, finding, refs)
        # Also detect any live booking landing on an active hold (plan sections 11 & 21).
        active_holds = await tx.all(tx.select(holds, holds.c.status == "active"))
        for h in active_holds:
            rng = h["nights"]
            if rng is None or rng.lower is None or rng.upper is None:
                continue
            for r in by_unit.get(h["unit_id"], []):
                if r["resource_id"] == h["for_reservation"]:
                    continue
                if r["arrival_date"] < rng.upper and r["departure_date"] > rng.lower:
                    await tx.set(holds, h["id"], status="contested")
                    if h["for_case"]:
                        _, dup = await enqueue(
                            tx,
                            services,
                            internal(
                                "timer",
                                services.now(),
                                {
                                    "case_id": h["for_case"],
                                    "hold_id": h["id"],
                                    "reservation_id": r["resource_id"],
                                    "note": "hold contested by new booking",
                                },
                                f"Hold {h['id']} on {h['unit_id']} was contested by booking {r['resource_id']}; find another replacement.",
                                dedupe=f"hold_contested:{h['id']}:{r['resource_id']}",
                                queue="live",
                            ),
                        )
                        if not dup:
                            events += 1
                    found += 1
                    break
    return result(events, found)


def _summary(unit_name: str, older: Any, newer: Any, nights: list[date]) -> str:
    def who(r: Any) -> str:
        name = r["guest_name"] or r["resource_id"]
        span = short_dates(r["arrival_date"], r["departure_date"])
        return f"{name} ({span}, {r['channel'] or 'direct'})"

    if len(nights) == 1:
        when = f"the night of {nights[0].day} {nights[0].strftime('%b')}"
    else:
        when = f"{len(nights)} nights from {short_dates(nights[0], nights[-1])}"
    return f"Double booking on {unit_name}: {who(older)} and {who(newer)} overlap on {when}"
