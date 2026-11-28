"""Mock payment adapter (plan section 10).

The real one would refund through the booking platform or the payment provider. Here a
payment is only acknowledged with a reference; the ``payouts`` row is the record.
"""

import hashlib
from typing import Any

from app.db.session import Tx

KINDS = ("refund", "compensation", "voucher")


async def pay(
    tx: Tx,
    services: Any,
    *,
    reservation_id: str,
    amount_eur: float,
    kind: str,
    decision_ticket_id: int,
    sequence: int,
) -> str:
    if kind not in KINDS:
        raise ValueError(f"unknown payout kind {kind}")
    key = f"{reservation_id}:{decision_ticket_id}:{kind}:{amount_eur:.2f}:{sequence}"
    return "pay:" + hashlib.sha256(key.encode()).hexdigest()[:16]
