from __future__ import annotations

import uuid
from typing import Any

from backend.app.clock import now_iso
from backend.app.ports.notification import NotificationRecord
from packages.storage.event_bus import SSEEventBus, get_event_bus
from services.interceptor.vault_guard import scrub_object_for_log, scrub_secrets_for_prompt


class NotificationStub:
    """In-process NotificationPort publishing onto Baton's SSEEventBus and keeping a delivery log."""

    def __init__(
        self,
        *,
        event_bus: SSEEventBus | None = None,
        max_log_size: int = 500,
    ) -> None:
        self._event_bus = event_bus
        self._max_log_size = max_log_size
        self._deliveries: list[NotificationRecord] = []

    def _bus(self) -> SSEEventBus:
        return self._event_bus if self._event_bus is not None else get_event_bus()

    async def send(
        self,
        *,
        channel: str,
        recipient: str,
        event_type: str,
        title: str = "",
        body: str = "",
        payload: dict[str, Any] | None = None,
    ) -> NotificationRecord:
        # Hard Rule 3: Never serialize raw access codes/keybox digits onto event bus or delivery log.
        safe_title = scrub_secrets_for_prompt(title)
        safe_body = scrub_secrets_for_prompt(body)
        safe_payload = scrub_object_for_log(dict(payload)) if payload else {}

        record = NotificationRecord(
            id=f"ntf-{uuid.uuid4().hex[:12]}",
            channel=channel,
            recipient=recipient,
            event_type=event_type,
            title=safe_title,
            body=safe_body,
            payload=safe_payload,
            delivered=True,
            provider="stub",
            created_at=now_iso(),
        )

        self._deliveries.append(record)
        if len(self._deliveries) > self._max_log_size:
            del self._deliveries[: len(self._deliveries) - self._max_log_size]

        await self._bus().publish(
            event_type,
            {
                "notificationId": record.id,
                "channel": record.channel,
                "recipient": record.recipient,
                "title": record.title,
                "body": record.body,
                "payload": record.payload,
                "createdAt": record.created_at,
            },
        )
        return record

    async def list_recent(self, limit: int = 50) -> list[NotificationRecord]:
        if limit <= 0:
            return []
        return list(self._deliveries[-limit:])

    @property
    def deliveries(self) -> list[NotificationRecord]:
        return list(self._deliveries)

    def clear(self) -> None:
        self._deliveries.clear()
