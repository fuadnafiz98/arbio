"""Money tools (plan sections 10 and 11).

``request_money_decision`` always creates a decision ticket. ``pay_out`` needs the id of
a decided ticket and can pay at most what was granted. A threat of a bad review is
recorded and shown to the decider, and it is excluded from the basis of the proposal.
"""

from typing import Any, Literal

from pydantic import BaseModel, Field

from app.db.models import reservations
from app.db.session import Tx
from app.tools.registry import ToolCtx, ToolError, registry


class MoneyDecision(BaseModel):
    reservation_id: str | None = None
    kind: Literal["refund", "compensation", "voucher"] = "compensation"
    amount_eur: float = Field(gt=0)
    basis: str = Field(
        description="How bad and how long: the reason for this amount. Never the review threat."
    )
    guest_asked_eur: float | None = None
    review_threat: bool = Field(
        False,
        description="The guest threatened a bad review. Shown to the decider; not part of the basis.",
    )
    decision_ticket_id: int | None = None
    granted_eur: float | None = None


async def _money_permission(
    ctx: ToolCtx, tx: Tx, args: MoneyDecision
) -> tuple[dict[str, Any], dict[str, Any]]:
    return {}, {"amount_eur": args.amount_eur, "kind": args.kind}


async def _money_decision(ctx: ToolCtx, tx: Tx, args: MoneyDecision, answer: Any) -> dict[str, Any]:
    unusual = []
    if args.guest_asked_eur:
        unusual.append(f"The guest asked for {args.guest_asked_eur:.0f} EUR.")
    if args.review_threat:
        unusual.append(
            "The guest mentioned a bad review. Arbio's rule: this does not change the amount."
        )
    return {
        "kind": "amount",
        "title": f"{args.kind.capitalize()}: {args.amount_eur:.0f} EUR proposed",
        "question": f"Grant up to {args.amount_eur:.0f} EUR?",
        "why": args.basis,
        "amount_eur": args.amount_eur,
        "unusual": " ".join(unusual) or None,
        "extra": {
            "basis": args.basis,
            "review_threat": args.review_threat,
            "money_kind": args.kind,
        },
    }


@registry.register(
    "request_money_decision",
    MoneyDecision,
    description="Propose an amount for a refund, compensation or voucher from how bad the problem was and how long it lasted. Always goes to a person.",
    group="money",
    permission=_money_permission,
    decision=_money_decision,
)
async def request_money_decision(ctx: ToolCtx, tx: Tx, args: MoneyDecision) -> dict[str, Any]:
    # Runs only once the decision is made (the gate always asks first).
    if not args.decision_ticket_id:
        raise ToolError("A money decision is always made by a person first")
    return {
        "decision_ticket_id": args.decision_ticket_id,
        "granted_eur": args.granted_eur,
        "kind": args.kind,
    }


class PayOut(BaseModel):
    decision_ticket_id: int
    amount_eur: float = Field(gt=0)
    kind: Literal["refund", "compensation", "voucher"] = "compensation"
    reservation_id: str | None = None


@registry.register(
    "pay_out",
    PayOut,
    description="Pay out what a decided ticket granted, through the payments adapter. Never more than was granted.",
    group="money",
)
async def pay_out(ctx: ToolCtx, tx: Tx, args: PayOut) -> dict[str, Any]:
    from app.stays.payouts import PayoutRefused
    from app.stays.payouts import pay_out as pay

    rid = args.reservation_id or (ctx.case["reservation_id"] if ctx.case else None)
    if not rid or not await tx.get(reservations, rid):
        raise ToolError("Unknown stay")
    try:
        return await pay(
            tx,
            ctx.services,
            decision_ticket_id=args.decision_ticket_id,
            amount_eur=args.amount_eur,
            kind=args.kind,
            reservation_id=rid,
            case_id=ctx.case_id,
        )
    except PayoutRefused as exc:
        raise ToolError(str(exc)) from exc
