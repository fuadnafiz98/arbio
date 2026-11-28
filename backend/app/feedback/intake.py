"""Storing feedback (plan section 23).

An admin's "this was wrong" names one decision and one reason; its effects are applied
at once (``effects.apply``) and stored on the row. Other signals (a guest's "it did not
work", a property manager's refusal) are stored with the same table.
"""

from typing import Any

from app.db.models import decisions, feedback
from app.db.session import Row, Tx
from app.feedback import effects as fx

REASONS = (
    "wrong_playbook",
    "wrong_step",
    "wrong_rule",
    "wrong_rank",
    "wrong_team",
    "wrong_vendor",
    "wrong_message",
    "wrong_timing",
    "wrong_source",
    "other",
)


class FeedbackError(Exception):
    def __init__(self, code: str, message: str, status: int = 422):
        super().__init__(message)
        self.code = code
        self.status = status


async def record_admin(
    tx: Tx,
    services: Any,
    *,
    decision_id: int,
    reason: str,
    note: str | None,
    sub: str,
    team: str | None,
) -> dict[str, Any]:
    if reason not in REASONS:
        raise FeedbackError("bad_reason", f"reason is one of {', '.join(REASONS)}")
    decision = await tx.get(decisions, decision_id)
    if decision is None:
        raise FeedbackError("not_found", "No such decision", 404)
    row = await tx.insert(
        feedback,
        {
            "decision_id": decision_id,
            "case_id": decision["case_id"],
            "from_type": "admin",
            "from_sub": sub,
            "reason": reason,
            "note": note,
            "effects": [],
            "at": services.now(),
        },
    )
    effects = await fx.apply(tx, services, row, decision, team=team)
    row = await tx.set(feedback, row["id"], effects=effects)
    assert row is not None
    return {**dict(row), "effects": effects}


async def record_signal(
    tx: Tx,
    services: Any,
    *,
    from_type: str,
    reason: str,
    sub: str | None = None,
    note: str | None = None,
    decision_id: int | None = None,
    case_id: int | None = None,
    ticket_id: int | None = None,
    effects: list[dict[str, Any]] | None = None,
) -> Row:
    """A signal from a guest, vendor or property manager, or an implicit one (an undo)."""
    return await tx.insert(
        feedback,
        {
            "decision_id": decision_id,
            "case_id": case_id,
            "ticket_id": ticket_id,
            "from_type": from_type,
            "from_sub": sub,
            "reason": reason,
            "note": note,
            "effects": effects or [],
            "at": services.now(),
        },
    )


async def record_guest_not_solved(
    tx: Tx, services: Any, *, case_id: int, need_id: int, sub: str, note: str | None
) -> Row:
    """The guest says the fix did not work: stored as feedback; the event reopens the need."""
    return await record_signal(
        tx,
        services,
        from_type="guest",
        reason="not_solved",
        sub=sub,
        note=note,
        case_id=case_id,
        effects=[{"kind": "case_event", "case_id": case_id, "need_id": need_id}],
    )
