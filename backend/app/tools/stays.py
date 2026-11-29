"""Stay tools: move and cancel a reservation through the mock booking adapter.

Hard rule 6: a decision, the guest's own yes and an active hold covering every night
must all exist; the call names them by id.
"""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from app.db.session import Tx
from app.tools.registry import ToolCtx, ToolError, registry


class MoveReservation(BaseModel):
    reservation_id: str
    to_unit_id: str
    hold_id: int
    consent_ticket_id: int | None = None
    decision_ticket_id: int | None = None


async def _decision(ctx: ToolCtx, tx: Tx, args: Any, answer: Any) -> dict[str, Any]:
    return {
        "kind": "choice",
        "title": f"Move stay {args.reservation_id}?",
        "options": [{"id": "approve", "label": "Yes, move"}, {"id": "reject", "label": "No"}],
    }


@registry.register(
    "move_reservation",
    MoveReservation,
    description="Commit a move to the held flat. Re-plans both flats' cleans, sets access, holds the old check-in message and queues the new one.",
    group="stay",
    decision=_decision,
)
async def move_reservation(ctx: ToolCtx, tx: Tx, args: MoveReservation) -> dict[str, Any]:
    from app.stays.changes import StayChangeRefused
    from app.stays.changes import move_reservation as move

    if not args.decision_ticket_id or not args.consent_ticket_id:
        raise ToolError("A move needs a decided decision ticket and the guest's consent ticket")
    try:
        return await move(
            tx,
            ctx.services,
            reservation_id=args.reservation_id,
            to_unit_id=args.to_unit_id,
            hold_id=args.hold_id,
            decision_ticket_id=args.decision_ticket_id,
            consent_ticket_id=args.consent_ticket_id,
            case_id=ctx.case_id,
        )
    except StayChangeRefused as exc:
        raise ToolError(str(exc)) from exc


class CancelReservation(BaseModel):
    reservation_id: str
    reason: str
    consent_ticket_id: int | None = None
    decision_ticket_id: int | None = None


async def _cancel_decision(ctx: ToolCtx, tx: Tx, args: Any, answer: Any) -> dict[str, Any]:
    return {
        "kind": "choice",
        "title": f"Cancel stay {args.reservation_id}?",
        "options": [{"id": "approve", "label": "Yes, cancel"}, {"id": "reject", "label": "No"}],
    }


@registry.register(
    "cancel_reservation",
    CancelReservation,
    description="Cancel a stay after a decision (and the guest's yes where they asked for it). The refund is a separate pay_out.",
    group="stay",
    decision=_cancel_decision,
)
async def cancel_reservation(ctx: ToolCtx, tx: Tx, args: CancelReservation) -> dict[str, Any]:
    from app.stays.changes import StayChangeRefused
    from app.stays.changes import cancel_reservation as cancel

    if not args.decision_ticket_id:
        raise ToolError("A cancellation needs a decided decision ticket")
    try:
        return await cancel(
            tx,
            ctx.services,
            reservation_id=args.reservation_id,
            decision_ticket_id=args.decision_ticket_id,
            consent_ticket_id=args.consent_ticket_id,
            case_id=ctx.case_id,
            reason=args.reason,
        )
    except StayChangeRefused as exc:
        raise ToolError(str(exc)) from exc


class UpdateStayTimes(BaseModel):
    reservation_id: str | None = Field(None, description="Defaults to this case's stay")
    approved_checkin_at: datetime | None = Field(
        None, description="Approved early or shifted check-in time (ISO datetime)"
    )
    approved_checkout_at: datetime | None = Field(
        None, description="Approved late or shifted check-out time (ISO datetime)"
    )
    actual_checkin_at: datetime | None = Field(None, description="Actual guest arrival time")
    actual_checkout_at: datetime | None = Field(
        None, description="Actual guest check-out time (triggers post-departure checks immediately)"
    )
    reason: str = Field(min_length=3, description="Why the stay timing changed")


@registry.register(
    "update_stay_times",
    UpdateStayTimes,
    description=(
        "Update a stay's effective check-in or check-out time (early check-in, late check-out, "
        "or actual departure/arrival), align smart-lock access windows, and immediately run "
        "declarative stay lifecycle triggers."
    ),
    group="stay",
)
async def update_stay_times(ctx: ToolCtx, tx: Tx, args: UpdateStayTimes) -> dict[str, Any]:
    from app.stays.lifecycle import record_stay_time_change

    rid = args.reservation_id or ctx.reservation_id
    if not rid:
        raise ToolError("No reservation_id given")
    if not any(
        (
            args.approved_checkin_at,
            args.approved_checkout_at,
            args.actual_checkin_at,
            args.actual_checkout_at,
        )
    ):
        raise ToolError("Provide at least one check-in or check-out timestamp to update")
    try:
        return await record_stay_time_change(
            tx,
            ctx.services,
            rid,
            approved_checkin_at=args.approved_checkin_at,
            approved_checkout_at=args.approved_checkout_at,
            actual_checkin_at=args.actual_checkin_at,
            actual_checkout_at=args.actual_checkout_at,
            reason=args.reason,
        )
    except ValueError as exc:
        raise ToolError(str(exc)) from exc
