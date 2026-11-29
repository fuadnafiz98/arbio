"""Sends ``outbound_calls`` rows after commit, with retries (plan section 8).

Credential handles stay handles; the notification service resolves them from
``secrets`` at send time and must not store the resolved body (section 25.4).
"""

import logging
from typing import Any

from app.db.models import messages, outbound_calls
from app.db.session import Row, Tx
from app.ingest.redact import HANDLE_RE
from app.messages.store import publish_delivery_update
from app.ports.notification import NotificationUnavailable

log = logging.getLogger(__name__)
MAX_ATTEMPTS = 5


async def _record_message_delivery(
    tx: Tx, services: Any, call: Row, status: str, **fields: Any
) -> None:
    message_id = call["message_id"]
    if message_id and call["operation"] == "send":
        await tx.set(messages, message_id, delivery_status=status, **fields)
        publish_delivery_update(tx, services, message_id)


async def release_scheduled(services: Any) -> int:
    """Scheduled automatic messages (such as the check-in guide) go out when due, unless held."""
    from sqlalchemy.dialects.postgresql import insert

    from app.db.models import conversations

    now = services.now()
    n = 0
    async with services.db.tx() as tx:
        due = await tx.all(
            tx.select(
                messages,
                messages.c.delivery_status == "scheduled",
                messages.c.held.is_(False),
                messages.c.scheduled_for <= now,
            )
        )
        for m in due:
            conv = await tx.get(conversations, m["conversation_id"])
            await tx.execute(
                insert(outbound_calls)
                .values(
                    organisation_id=tx.org,
                    idem_key=f"ntf:scheduled:{m['id']}",
                    port="notification",
                    operation="send",
                    body={
                        "message_id": m["id"],
                        "recipient": {
                            "type": conv["counterpart_type"],
                            "ref": conv["counterpart_ref"],
                        }
                        if conv
                        else None,
                        "channel": "auto",
                        "category": m["category"] or "reply",
                        "language": m["language"],
                        "body": m["text"],
                        "secrets": [
                            {"placeholder": h, "handle": h}
                            for h in sorted({x.group(0) for x in HANDLE_RE.finditer(m["text"])})
                        ],
                    },
                    message_id=m["id"],
                )
                .on_conflict_do_nothing(index_elements=["idem_key"])
            )
            await tx.set(messages, m["id"], delivery_status="queued", at=now)
            n += 1
    return n


async def dispatch_pending(services: Any, limit: int = 100) -> int:
    from datetime import timedelta

    import sqlalchemy as sa

    await release_scheduled(services)
    now = services.now()
    async with services.db.tx() as tx:
        rows = await tx.all(
            tx.select(
                outbound_calls,
                outbound_calls.c.status == "pending",
                sa.or_(
                    outbound_calls.c.deliver_after.is_(None),
                    outbound_calls.c.deliver_after <= now,
                ),
            )
            .order_by(outbound_calls.c.id)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        for row in rows:
            await tx.set(outbound_calls, row["id"], status="sending")
    sent = 0
    for row in rows:
        body = row["body"]
        try:
            if row["operation"] == "send":
                result = await services.notification.send(body, row["idem_key"])
            elif row["operation"] == "hold":
                result = await services.notification.hold(
                    body["notification_id"], body.get("reason", ""), row["idem_key"]
                )
            elif row["operation"] == "release":
                result = await services.notification.release(
                    body["notification_id"], body.get("reason", ""), row["idem_key"]
                )
            else:
                raise ValueError(f"unknown operation {row['operation']}")
        except NotificationUnavailable:
            async with services.db.tx() as tx:
                attempts = row["attempts"] + 1
                backoff = min(60, 2**attempts)
                await tx.set(
                    outbound_calls,
                    row["id"],
                    attempts=attempts,
                    status="failed" if attempts >= MAX_ATTEMPTS else "pending",
                    deliver_after=services.now() + timedelta(seconds=backoff)
                    if attempts < MAX_ATTEMPTS
                    else row["deliver_after"],
                )
                if attempts >= MAX_ATTEMPTS:
                    await _record_message_delivery(tx, services, row, "failed")
            continue
        except Exception:
            log.exception("Outbound call %s failed unexpectedly", row["id"])
            async with services.db.tx() as tx:
                await tx.set(
                    outbound_calls,
                    row["id"],
                    attempts=row["attempts"] + 1,
                    status="failed",
                )
                await _record_message_delivery(tx, services, row, "delivery_unknown")
            continue
        async with services.db.tx() as tx:
            await tx.set(
                outbound_calls,
                row["id"],
                status="sent",
                attempts=row["attempts"] + 1,
                response=result.model_dump(),
                sent_at=services.now(),
            )
            await _record_message_delivery(
                tx, services, row, result.status, notification_id=result.id
            )
        sent += 1
    return sent
