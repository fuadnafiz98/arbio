"""The coordinator for unit-nights (plan section 11).

Before any tool call that claims unit-nights, it inserts a hold. A constraint violation
means another case holds those nights; the coordinator then creates one joint choice
decision naming both cases. Holds are released on refusal, expiry or case close.
"""

from datetime import date
from typing import Any

from asyncpg.exceptions import ExclusionViolationError
from sqlalchemy.dialects.postgresql import Range
from sqlalchemy.exc import IntegrityError

from app.db.models import holds
from app.db.session import Row, Tx


class HoldConflict(Exception):
    def __init__(self, other: Row | None):
        super().__init__("nights already held")
        self.other = other


async def place_hold(
    tx: Tx,
    *,
    unit_id: str,
    start: date,
    end: date,
    case_id: int | None,
    reservation_id: str | None,
    reason: str,
) -> Row:
    nights = Range(start, end, bounds="[)")
    other = await tx.first(
        tx.select(
            holds,
            holds.c.unit_id == unit_id,
            holds.c.status == "active",
            holds.c.nights.overlaps(nights),
        )
    )
    if other:
        if other["for_case"] == case_id and other["for_reservation"] == reservation_id:
            old = other["nights"]
            new_start = min(old.lower, start) if old and old.lower else start
            new_end = max(old.upper, end) if old and old.upper else end
            if old and (new_start < old.lower or new_end > old.upper):
                extended = Range(new_start, new_end, bounds="[)")
                try:
                    async with tx.conn.begin_nested():
                        updated = await tx.set(holds, other["id"], nights=extended)
                        if updated:
                            return updated
                except IntegrityError as exc:
                    if isinstance(
                        getattr(exc.orig, "__cause__", None), ExclusionViolationError
                    ) or "one_hold_per_night" in str(exc):
                        clash = await tx.first(
                            tx.select(
                                holds,
                                holds.c.unit_id == unit_id,
                                holds.c.status == "active",
                                holds.c.id != other["id"],
                                holds.c.nights.overlaps(extended),
                            )
                        )
                        raise HoldConflict(clash) from exc
                    raise
            return other
        raise HoldConflict(other)
    try:
        async with tx.conn.begin_nested():
            return await tx.insert(
                holds,
                {
                    "unit_id": unit_id,
                    "nights": nights,
                    "for_case": case_id,
                    "for_reservation": reservation_id,
                    "status": "active",
                    "reason": reason,
                },
            )
    except IntegrityError as exc:
        if isinstance(
            getattr(exc.orig, "__cause__", None), ExclusionViolationError
        ) or "one_hold_per_night" in str(exc):
            other = await tx.first(
                tx.select(
                    holds,
                    holds.c.unit_id == unit_id,
                    holds.c.status == "active",
                    holds.c.nights.overlaps(nights),
                )
            )
            raise HoldConflict(other) from exc
        raise


async def release(tx: Tx, services: Any, hold_id: int, *, reason: str) -> Row | None:
    return await tx.set(
        holds, hold_id, status="released", released_at=services.now(), reason=reason
    )


async def release_for_case(tx: Tx, services: Any, case_id: int) -> int:
    rows = await tx.all(tx.select(holds, holds.c.for_case == case_id, holds.c.status == "active"))
    for r in rows:
        await release(tx, services, r["id"], reason="case closed")
    return len(rows)
