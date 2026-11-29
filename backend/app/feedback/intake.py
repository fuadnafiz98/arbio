"""Storing feedback (plan section 23).

An admin's "this was wrong" names one decision and one reason; its effects are applied
at once (``effects.apply``) and stored on the row. Other signals (a guest's "it did not
work", a property manager's refusal) are stored with the same table.
"""

from typing import Any

from app.db.models import cases, decisions, feedback
from app.db.session import Row, Tx
from app.feedback import effects as fx
from app.ingest.redact import HANDLE_RE, Scope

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
    notify_case: bool = True,
) -> dict[str, Any]:
    if reason not in REASONS:
        raise FeedbackError("bad_reason", f"reason is one of {', '.join(REASONS)}")
    deduplicate = reason in {"wrong_rule", "wrong_message"}
    decision_query = tx.select(decisions, decisions.c.id == decision_id)
    decision = await tx.first(decision_query.with_for_update() if deduplicate else decision_query)
    if decision is None:
        raise FeedbackError("not_found", "No such decision", 404)
    if deduplicate:
        case = await tx.get(cases, decision["case_id"]) if decision["case_id"] else None
        if note is not None:
            scope = Scope(
                reservation_id=case["reservation_id"] if case else None,
                unit_id=case["unit_id"] if case else None,
                fallback_id="feedback",
            )
            scrubbed, _ = services.redactor.scrub(note, scope)
            note = HANDLE_RE.sub("[access detail removed]", scrubbed or "").strip() or None
        existing = await tx.first(
            tx.select(
                feedback,
                feedback.c.decision_id == decision_id,
                feedback.c.from_type == "admin",
                feedback.c.from_sub == sub,
                feedback.c.reason == reason,
                feedback.c.note.is_not_distinct_from(note),
            ).order_by(feedback.c.id)
        )
        if existing is not None:
            return dict(existing)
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
    effects = await fx.apply(tx, services, row, decision, team=team, notify_case=notify_case)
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
