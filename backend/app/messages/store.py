"""Every outgoing message is stored first; delivery is a row in ``outbound_calls``.

The row is written in the same transaction as the message and sent after commit by
the dispatcher (section 5). Credential handles stay handles here; the notification
service resolves them at send time from ``secrets`` (section 25.4).
"""

from datetime import datetime
from typing import Any

from sqlalchemy.dialects.postgresql import insert

from app.db.models import conversations, messages, outbound_calls, reservations
from app.db.session import Row, Tx
from app.events.stream import Audience
from app.ingest.redact import HANDLE_RE


async def conversation_for(
    tx: Tx,
    *,
    reservation_id: str | None,
    counterpart_type: str = "guest",
    counterpart_ref: str | None = None,
    channel: str | None = None,
) -> Row:
    ref = counterpart_ref or reservation_id
    where = [
        conversations.c.counterpart_type == counterpart_type,
        conversations.c.counterpart_ref == ref,
    ]
    if reservation_id:
        where.append(conversations.c.reservation_id == reservation_id)
    row = await tx.first(tx.select(conversations, *where).order_by(conversations.c.id))
    if row:
        return row
    if channel is None and reservation_id:
        rsv = await tx.get(reservations, reservation_id)
        channel = rsv["channel"] if rsv else None
    return await tx.insert(
        conversations,
        {
            "reservation_id": reservation_id,
            "counterpart_type": counterpart_type,
            "counterpart_ref": ref,
            "channel": channel or "app",
        },
    )


async def add_inbound(
    tx: Tx,
    services: Any,
    *,
    conversation: Row,
    at: datetime,
    text: str,
    sender_type: str,
    sender_name: str | None,
    source: str,
    attachments: list[dict[str, Any]] | None = None,
    case_id: int | None = None,
    modality: str | None = None,
    idem_key: str | None = None,
) -> Row:
    stmt = (
        insert(messages)
        .values(
            organisation_id=tx.org,
            conversation_id=conversation["id"],
            case_id=case_id,
            at=at,
            direction="in",
            sender_type=sender_type,
            sender_name=sender_name,
            text=text,
            attachments=attachments or [],
            modality=modality,
            source=source,
            delivery_status="received",
            idem_key=idem_key,
        )
        .on_conflict_do_nothing(index_elements=["idem_key"])
        .returning(messages)
    )
    row = await tx.first(stmt)
    if row is None:
        existing = await tx.first(tx.select(messages, messages.c.idem_key == idem_key))
        assert existing is not None
        return existing
    tx.after_commit(lambda: _publish(services, row, conversation))
    return row


async def send_outbound(
    tx: Tx,
    services: Any,
    *,
    conversation: Row,
    text: str,
    sender_type: str,
    sender_name: str,
    source: str,
    at: datetime,
    language: str | None = None,
    case_id: int | None = None,
    category: str = "reply",
    reply_draft_id: int | None = None,
    recipient: dict[str, Any] | None = None,
    priority: str = "normal",
    idem_key: str,
    correlation_id: int | None = None,
    modality: str | None = None,
    event_id: int | None = None,
    scheduled_for: datetime | None = None,
    deliver_after: datetime | None = None,
    decision_id: int | None = None,
) -> Row:
    is_future_scheduled = scheduled_for is not None and scheduled_for > at
    stmt = (
        insert(messages)
        .values(
            organisation_id=tx.org,
            conversation_id=conversation["id"],
            case_id=case_id,
            at=at,
            direction="out",
            sender_type=sender_type,
            sender_name=sender_name,
            text=text,
            language=language,
            source=source,
            category=category,
            is_automation=sender_type in ("agent", "automation"),
            reply_draft_id=reply_draft_id,
            modality=modality,
            event_id=event_id,
            scheduled_for=scheduled_for,
            delivery_status="scheduled" if is_future_scheduled else "queued",
            idem_key=idem_key,
        )
        .on_conflict_do_nothing(index_elements=["idem_key"])
        .returning(messages)
    )
    row = await tx.first(stmt)
    if row is None:  # a repeated call returns the first result (section 8)
        existing = await tx.first(tx.select(messages, messages.c.idem_key == idem_key))
        assert existing is not None
        return existing
    if is_future_scheduled:
        # Quiet-hours or future scheduled messages are released by dispatcher.release_scheduled when due.
        tx.after_commit(lambda: _publish(services, row, conversation))
        return row
    handles = sorted(set(m.group(0) for m in HANDLE_RE.finditer(text)))
    body = {
        "message_id": row["id"],
        "recipient": recipient
        or {"type": conversation["counterpart_type"], "ref": conversation["counterpart_ref"]},
        "channel": "auto",
        "category": category,
        "language": language,
        "body": text,
        "secrets": [{"placeholder": h, "handle": h} for h in handles],
        "case_ref": case_id,
        "priority": priority,
        "send_at": scheduled_for.isoformat() if scheduled_for else None,
        "correlation_id": correlation_id,
    }
    await tx.execute(
        insert(outbound_calls)
        .values(
            organisation_id=tx.org,
            idem_key=f"ntf:{idem_key}",
            port="notification",
            operation="send",
            body=body,
            deliver_after=deliver_after,
            decision_id=decision_id,
            message_id=row["id"],
        )
        .on_conflict_do_nothing(index_elements=["idem_key"])
    )
    tx.after_commit(lambda: _publish(services, row, conversation))
    tx.after_commit(services.wake.set)
    return row


def _publish(services: Any, row: Row, conversation: Row) -> None:
    rsv = conversation["reservation_id"]
    services.bus.publish(
        "message.created",
        row["id"],
        f"{row['direction']} message",
        row["at"],
        Audience(
            reservation_ids=(rsv,) if rsv and conversation["counterpart_type"] == "guest" else ()
        ),
        case_id=row["case_id"],
    )


def publish_delivery_update(tx: Tx, services: Any, message_id: int) -> None:
    tx.after_commit(
        lambda: services.bus.publish(
            "message.updated", message_id, "Message delivery updated", services.now()
        )
    )


async def thread(tx: Tx, conversation_id: int, *, include_scheduled: bool = False) -> list[Row]:
    stmt = tx.select(messages, messages.c.conversation_id == conversation_id)
    if not include_scheduled:
        stmt = stmt.where(messages.c.delivery_status != "scheduled")
    return await tx.all(stmt.order_by(messages.c.at, messages.c.id))


async def guest_thread(
    tx: Tx, reservation_id: str, *, include_scheduled: bool = False
) -> list[Row]:
    convs = await tx.all(
        tx.select(
            conversations,
            conversations.c.reservation_id == reservation_id,
            conversations.c.counterpart_type == "guest",
        )
    )
    out: list[Row] = []
    for c in convs:
        out += await thread(tx, c["id"], include_scheduled=include_scheduled)
    return sorted(out, key=lambda r: (r["at"], r["id"]))
