"""Refunds, compensation and vouchers (plan sections 10 and 11, hard rule 4).

``pay_out`` needs a decided decision ticket and pays at most what that decision granted,
minus what was already paid on it. The payment goes through the payment adapter and is
recorded as a ``payouts`` row.
"""

from decimal import Decimal
from typing import Any

import sqlalchemy as sa

from app.adapters import payments
from app.db.models import payouts, tickets
from app.db.session import Row, Tx
from app.events.stream import Audience

LIVE_PAYOUT = ("recorded", "sent")


class PayoutRefused(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def granted_amount(ticket: Row) -> float | None:
    """What the decider granted: the amount, the chosen option's amount, or the ceiling."""
    result = ticket["result"] or {}
    kind = ticket["kind"]
    if kind == "amount":
        return _num(result.get("amount_eur"))
    if kind == "conditional":
        if result.get("approve") is False:
            return None
        return _num(result.get("ceiling_eur")) or _num(result.get("amount_eur"))
    if kind == "choice":
        if result.get("amount_eur") is not None:
            return _num(result["amount_eur"])
        for opt in (ticket["decision"] or {}).get("options", []):
            if opt.get("id") == result.get("option_id"):
                return _num(opt.get("amount_eur"))
    return None


def _num(value: Any) -> float | None:
    return float(value) if value is not None else None


async def paid_on(tx: Tx, decision_ticket_id: int) -> float:
    total = await tx.scalar(
        tx.select_cols(payouts, sa.func.coalesce(sa.func.sum(payouts.c.amount_eur), 0)).where(
            payouts.c.decision_ticket_id == decision_ticket_id,
            payouts.c.status.in_(LIVE_PAYOUT),
        )
    )
    return float(total or 0)


async def pay_out(
    tx: Tx,
    services: Any,
    *,
    decision_ticket_id: int,
    amount_eur: float,
    kind: str,
    reservation_id: str,
    case_id: int | None,
) -> dict[str, Any]:
    if kind not in payments.KINDS:
        raise PayoutRefused("bad_kind", f"kind is one of {', '.join(payments.KINDS)}")
    if amount_eur is None or amount_eur <= 0:
        raise PayoutRefused("bad_amount", "The amount must be above zero")
    t = await tx.first(tx.select(tickets, tickets.c.id == decision_ticket_id).with_for_update())
    if t is None or t["type"] != "decision":
        raise PayoutRefused("no_decision", "A decided decision ticket is required")
    if t["status"] != "decided":
        raise PayoutRefused("decision_not_decided", f"Decision {t['id']} is {t['status']}")
    about = t["reservation_id"] or (t["decision"] or {}).get("reservation_id")
    if about and about != reservation_id:
        raise PayoutRefused("decision_other_stay", "The decision is about another stay")
    granted = granted_amount(t)
    if granted is None:
        raise PayoutRefused("nothing_granted", "The decision granted no amount")
    already = await paid_on(tx, decision_ticket_id)
    left = round(granted - already, 2)
    if round(float(amount_eur), 2) > left:
        raise PayoutRefused(
            "above_granted",
            f"{amount_eur:.2f} EUR is above what is left of the grant ({left:.2f} of "
            f"{granted:.2f} EUR)",
        )
    count = await tx.count(payouts, payouts.c.decision_ticket_id == decision_ticket_id)
    ref = await payments.pay(
        tx,
        services,
        reservation_id=reservation_id,
        amount_eur=float(amount_eur),
        kind=kind,
        decision_ticket_id=decision_ticket_id,
        sequence=count + 1,
    )
    now = services.now()
    row = await tx.insert(
        payouts,
        {
            "reservation_id": reservation_id,
            "case_id": case_id,
            "decision_ticket_id": decision_ticket_id,
            "kind": kind,
            "amount_eur": Decimal(f"{float(amount_eur):.2f}"),
            "status": "sent",
            "adapter_ref": ref,
            "at": now,
        },
    )
    services.bus.publish(
        "case.updated",
        case_id,
        f"{kind} of {float(amount_eur):.2f} EUR paid",
        now,
        Audience(),
    )
    return {
        "payout_id": row["id"],
        "amount_eur": float(row["amount_eur"]),
        "status": row["status"],
        "adapter_ref": ref,
        "granted_eur": granted,
        "left_eur": round(left - float(amount_eur), 2),
    }
