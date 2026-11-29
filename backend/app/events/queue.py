"""The event queue: an ``events`` table in Postgres and one worker.

Every inbound text is scrubbed of credentials before it is stored.
A repeated ``dedupe_key`` returns the original event and processes nothing twice.

Design note: the queue is a table in the same Postgres as the records, so an event is
stored in the caller's transaction and there is no broker to run. The trade is
throughput: a handful of workers polling a table suits a guest inbox, not a high-volume
stream.
"""

import hashlib
import json
from datetime import timedelta
from typing import Any

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert

from app.db.models import events
from app.db.session import Row, Tx
from app.events.envelope import EventIn, queue_for
from app.ingest.redact import Scope


def _default_key(ev: EventIn) -> str:
    sender = {"source": ev.source, "by": ev.by} if ev.kind == "operational_message" else {}
    body = json.dumps(
        {
            "k": ev.kind,
            "at": ev.at.isoformat() if ev.at else None,
            "r": ev.refs,
            "t": ev.text,
            **sender,
        },
        sort_keys=True,
        default=str,
    )
    return "auto:" + hashlib.sha256(body.encode()).hexdigest()[:24]


async def enqueue(tx: Tx, services: Any, ev: EventIn) -> tuple[int, bool]:
    """Store an event. Returns (event_id, duplicate)."""
    at = ev.at or services.now()
    key = ev.dedupe_key or _default_key(ev)
    existing = await tx.first(tx.select(events, events.c.dedupe_key == key))
    if existing:
        return existing["id"], True
    rsv_id = ev.refs.get("reservationResourceId") or ev.refs.get("reservation_id")
    unit_id = ev.refs.get("unitResourceId") or ev.refs.get("unit_id")
    prop_id = ev.refs.get("property_id")
    if not (rsv_id or unit_id or prop_id) and ev.text:
        from app.routing.places import PlaceIndex

        places = await PlaceIndex.build(tx)
        matched = places.resolve(ev.text)
        if matched:
            if matched.scope_type == "unit":
                unit_id = matched.scope_id
            prop_id = matched.property_id or (
                matched.scope_id if matched.scope_type == "property" else None
            )
    fallback_id = "evt-" + hashlib.sha256(key.encode()).hexdigest()[:12]
    scope = Scope(rsv_id, unit_id, prop_id, fallback_id=fallback_id)
    text, found = services.redactor.scrub(ev.text, scope)
    if found:
        from app.ingest import credentials as vault_store

        for f in found:
            if f.scope_type:
                await vault_store.register(
                    tx, services.vault, f, source_ref=f"event:{key}", source_at=at
                )
            services.redactor.remember(f.value, f.handle)
    stmt = (
        insert(events)
        .values(
            organisation_id=tx.org,
            at=at,
            kind=ev.kind,
            queue=queue_for(ev),
            source=ev.source,
            sender_type=ev.sender_type,
            by_name=ev.by,
            refs=ev.refs,
            text=text,
            attachments=[a.model_dump() for a in ev.attachments],
            dedupe_key=key,
            status="queued",
        )
        .on_conflict_do_nothing(constraint="uq_events_org_dedupe")
        .returning(events.c.id)
    )
    new_id = await tx.scalar(stmt)
    if new_id is None:
        row = await tx.first(tx.select(events, events.c.dedupe_key == key))
        assert row is not None
        return row["id"], True
    services.analytics.log(
        "event_log",
        {
            "organisation_id": str(tx.org),
            "at": at,
            "event_id": new_id,
            "kind": ev.kind,
            "source": ev.source,
            "case_id": int(ev.refs.get("case_id") or 0),
            "status": "queued",
            "summary": (text or "")[:200],
        },
    )
    tx.after_commit(services.wake.set)
    return new_id, False


GUEST_KINDS = ("guest_message", "voice_turn")


def _rsv_of(table: Any) -> Any:
    return sa.func.coalesce(
        table.c.refs["reservationResourceId"].astext, table.c.refs["reservation_id"].astext
    )


def _pending_guest(g: Any, now: Any) -> list[Any]:
    """A guest message or voice turn not handled yet (queued and due, or in a turn)."""
    return [
        g.c.kind.in_(GUEST_KINDS),
        sa.or_(g.c.status == "processing", sa.and_(g.c.status == "queued", g.c.at <= now)),
    ]


async def guest_event_pending(tx: Tx, reservation_id: str | None, *, now: Any) -> bool:
    """The guest wrote and that message has not been answered by a live turn yet."""
    if not reservation_id:
        return False
    return (
        await tx.count(events, *_pending_guest(events, now), _rsv_of(events) == reservation_id)
        > 0
    )


async def claim_next(tx: Tx, now: Any, *, queue: str | None = None) -> Row | None:
    """Take the oldest due event in ``queue`` (FIFO by at, id), skipping locked rows."""
    where = [events.c.status == "queued", events.c.at <= now]
    if queue is not None:
        where.append(events.c.queue == queue)
    if queue == "background":
        # Background work on a stay waits while a guest message on it is still in flight.
        from app.db.models import cases

        g = events.alias("guest_ev")
        rsv = sa.func.coalesce(
            _rsv_of(events),
            sa.select(cases.c.reservation_id)
            .where(
                cases.c.organisation_id == events.c.organisation_id,
                sa.cast(cases.c.id, sa.Text) == events.c.refs["case_id"].astext,
            )
            .correlate(events)
            .scalar_subquery(),
        )
        where.append(
            ~sa.exists()
            .where(
                g.c.organisation_id == events.c.organisation_id,
                *_pending_guest(g, now),
                _rsv_of(g) == rsv,
            )
            .correlate(events)
        )
    stmt = (
        tx.select(events, *where)
        .order_by(events.c.at, events.c.id)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    row = await tx.first(stmt)
    if row:
        await tx.execute(tx.update(events, events.c.id == row["id"]).values(status="processing"))
    return row


async def claim_burst(tx: Tx, first: Row) -> list[Row]:
    """Guest messages from one sender within 60 seconds are handled in one turn."""
    rsv = (first["refs"] or {}).get("reservationResourceId")
    if first["kind"] != "guest_message" or not rsv:
        return []
    stmt = (
        tx.select(
            events,
            events.c.status == "queued",
            events.c.kind == "guest_message",
            events.c.refs["reservationResourceId"].astext == rsv,
            events.c.at <= first["at"] + timedelta(seconds=60),
        )
        .order_by(events.c.at, events.c.id)
        .with_for_update(skip_locked=True)
    )
    rows = await tx.all(stmt)
    for r in rows:
        await tx.execute(tx.update(events, events.c.id == r["id"]).values(status="processing"))
    return rows


async def depth(tx: Tx) -> int:
    return await tx.count(events, events.c.status == "queued")
