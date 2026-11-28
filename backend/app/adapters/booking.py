"""Mock booking adapter over the pack's ``reservations`` table (plan section 10).

The real one would call the PMS. Here a move changes the reservation's unit (and the
``unitResourceId`` in its raw record) and a cancellation changes its lifecycle state.
Each returns an ``adapter_ref`` that is stored on the ``reservation_changes`` row.
"""

from typing import Any

from app.db.models import reservations, units
from app.db.session import Tx


async def move(tx: Tx, services: Any, *, reservation_id: str, to_unit_id: str) -> str:
    rsv = await tx.get(reservations, reservation_id)
    unit = await tx.get(units, to_unit_id)
    if rsv is None or unit is None:
        raise LookupError("reservation or unit")
    raw = dict(rsv["raw"] or {})
    raw["unitResourceId"] = to_unit_id
    if "listingName" in raw:
        raw["listingName"] = unit["name"]
    await tx.execute(
        tx.update(reservations, reservations.c.resource_id == reservation_id).values(
            unit_id=to_unit_id, raw=raw
        )
    )
    return f"bkg:move:{reservation_id}:{to_unit_id}:{services.now().isoformat()}"


async def cancel(tx: Tx, services: Any, *, reservation_id: str, reason: str) -> str:
    rsv = await tx.get(reservations, reservation_id)
    if rsv is None:
        raise LookupError("reservation")
    raw = dict(rsv["raw"] or {})
    raw["lifecycleState"] = "cancelled"
    raw["cancellationReason"] = reason
    await tx.execute(
        tx.update(reservations, reservations.c.resource_id == reservation_id).values(
            lifecycle_state="cancelled", raw=raw
        )
    )
    return f"bkg:cancel:{reservation_id}:{services.now().isoformat()}"
