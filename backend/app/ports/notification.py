"""Notification port: delivery beyond the app (plan section 25.4)."""

from typing import Any, Protocol

from pydantic import BaseModel


class NotificationResult(BaseModel):
    id: str
    status: str
    channel: str | None = None


class NotificationPort(Protocol):
    mode: str

    async def send(self, body: dict[str, Any], idem_key: str) -> NotificationResult: ...

    async def get(self, notification_id: str) -> NotificationResult: ...

    async def hold(
        self, notification_id: str, reason: str, idem_key: str
    ) -> NotificationResult: ...

    async def release(
        self, notification_id: str, reason: str, idem_key: str
    ) -> NotificationResult: ...


class NotificationUnavailable(Exception):
    """The notification service could not be reached; the call stays queued."""
