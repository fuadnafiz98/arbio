"""PostgreSQL storage for call lifecycle and transcript events."""

import sqlalchemy as sa

from app.api.deps import ApiError
from app.api.ui.schema import CallEvent, CallSession
from app.db.models import call_events, call_sessions
from app.db.session import Tx

TERMINAL = {"ended", "declined", "missed", "dropped"}


async def load(tx: Tx, session_id: str, *, lock: bool = False) -> CallSession:
    stmt = tx.select(call_sessions, call_sessions.c.id == session_id)
    row = await tx.first(stmt.with_for_update() if lock else stmt)
    if row is None:
        raise ApiError(404, "not_found", "Call session unavailable")
    return CallSession.model_validate(row["body"])


def values(session: CallSession) -> dict:
    return {"status": session.status, "body": session.model_dump(mode="json")}


async def append(tx: Tx, session: CallSession, kind: str, **kwargs) -> CallEvent:
    # The session row is locked by the caller to serialize event numbering.
    last = await tx.scalar(
        tx.select_cols(call_events, sa.func.max(call_events.c.seq)).where(
            call_events.c.session_id == session.id,
        )
    )
    event = CallEvent(session_id=session.id, seq=(last or 0) + 1, kind=kind, **kwargs)
    await tx.insert(
        call_events,
        {
            "session_id": session.id,
            "seq": event.seq,
            "body": event.model_dump(mode="json"),
        },
    )
    return event
