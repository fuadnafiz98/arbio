"""Agent sessions: one per case and one per fault, append-only (plan section 9).

Every event, model output, tool call, tool result and staff note is stored verbatim.
One turn at a time per session, enforced with a lease on the ``agent_sessions`` row;
an expired lease is taken over by the next worker, which resumes from the last
committed step. Leases use wall-clock time, not the simulated clock.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert

from app.db.models import agent_sessions, session_messages
from app.db.session import Row, Tx
from app.events.stream import Audience

LEASE_SECONDS = 120


class SessionBusy(Exception):
    pass


async def ensure(tx: Tx, subject_type: str, subject_id: int) -> Row:
    stmt = (
        insert(agent_sessions)
        .values(organisation_id=tx.org, subject_type=subject_type, subject_id=subject_id)
        .on_conflict_do_nothing(constraint="uq_agent_sessions_subject")
        .returning(agent_sessions)
    )
    row = await tx.first(stmt)
    if row:
        return row
    row = await tx.first(
        tx.select(
            agent_sessions,
            agent_sessions.c.subject_type == subject_type,
            agent_sessions.c.subject_id == subject_id,
        )
    )
    assert row is not None
    return row


async def for_subject(tx: Tx, subject_type: str, subject_id: int) -> Row | None:
    return await tx.first(
        tx.select(
            agent_sessions,
            agent_sessions.c.subject_type == subject_type,
            agent_sessions.c.subject_id == subject_id,
        )
    )


async def append(
    services: Any,
    session_id: int,
    role: str,
    *,
    text: str | None = None,
    raw: dict[str, Any] | None = None,
    tool: str | None = None,
    idem_key: str | None = None,
    verdict: str | None = None,
    model: str | None = None,
    tier: int | None = None,
    tokens_in: int | None = None,
    tokens_out: int | None = None,
    event_id: int | None = None,
    decision_id: int | None = None,
    tx: Tx | None = None,
) -> int:
    """Append one step in its own short transaction and publish it to the stream."""

    async def write(t: Tx) -> int:
        seq = await t.scalar(
            t.update(agent_sessions, agent_sessions.c.id == session_id)
            .values(
                last_seq=agent_sessions.c.last_seq + 1,
                tokens_total=agent_sessions.c.tokens_total + (tokens_in or 0) + (tokens_out or 0),
                updated_at=sa.func.now(),
            )
            .returning(agent_sessions.c.last_seq)
        )
        await t.insert(
            session_messages,
            {
                "session_id": session_id,
                "seq": seq,
                "at": services.now(),
                "role": role,
                "raw": raw or {},
                "text": text,
                "tool": tool,
                "idem_key": idem_key,
                "verdict": verdict,
                "model": model,
                "tier": tier,
                "tokens_in": tokens_in,
                "tokens_out": tokens_out,
                "event_id": event_id,
                "decision_id": decision_id,
            },
        )
        return int(seq)

    if tx is not None:
        seq = await write(tx)
    else:
        async with services.db.tx() as t:
            seq = await write(t)
    services.bus.publish(
        "session.step",
        session_id,
        f"{role}{': ' + tool if tool else ''}",
        services.now(),
        Audience(),
        seq=seq,
        role=role,
        verdict=verdict,
    )
    return seq


@asynccontextmanager
async def lease(services: Any, session_id: int) -> AsyncIterator[None]:
    owner = services.worker_id
    now = datetime.now(UTC)
    async with services.db.tx() as tx:
        got = await tx.scalar(
            tx.update(
                agent_sessions,
                agent_sessions.c.id == session_id,
                sa.or_(
                    agent_sessions.c.lease_until.is_(None),
                    agent_sessions.c.lease_until < now,
                    agent_sessions.c.lease_owner == owner,
                ),
            )
            .values(lease_owner=owner, lease_until=now + timedelta(seconds=LEASE_SECONDS))
            .returning(agent_sessions.c.id)
        )
    if not got:
        raise SessionBusy(str(session_id))
    try:
        yield
    finally:
        async with services.db.tx() as tx:
            await tx.execute(
                tx.update(
                    agent_sessions,
                    agent_sessions.c.id == session_id,
                    agent_sessions.c.lease_owner == owner,
                ).values(lease_owner=None, lease_until=None)
            )


async def find_idem(tx: Tx, session_id: int, idem_key: str) -> Row | None:
    """The stored result of a changing call with this key, if the call already ran."""
    return await tx.first(
        tx.select(
            session_messages,
            session_messages.c.session_id == session_id,
            session_messages.c.idem_key == idem_key,
            session_messages.c.role == "tool_result",
        )
    )


async def transcript(
    tx: Tx, session_id: int, *, after_seq: int = 0, upto_seq: int | None = None, limit: int = 200
) -> list[Row]:
    stmt = tx.select(
        session_messages,
        session_messages.c.session_id == session_id,
        session_messages.c.seq > after_seq,
    )
    if upto_seq is not None:
        stmt = stmt.where(session_messages.c.seq <= upto_seq)
    return await tx.all(stmt.order_by(session_messages.c.seq).limit(limit))


async def last_turns(tx: Tx, session_id: int, n: int = 20) -> list[Row]:
    rows = await tx.all(
        tx.select(session_messages, session_messages.c.session_id == session_id)
        .order_by(session_messages.c.seq.desc())
        .limit(n * 4)
    )
    return list(reversed(rows))
