"""Marks a stored message as delivered and does nothing else (section 25.6)."""

from typing import Any

from app.ports.notification import NotificationResult


class NotificationStub:
    mode = "stub"

    def __init__(self) -> None:
        self.sent: dict[str, dict[str, Any]] = {}

    async def send(self, body: dict[str, Any], idem_key: str) -> NotificationResult:
        nid = f"ntf-{body.get('message_id', len(self.sent) + 1)}"
        # The stub never stores a resolved body; it only keeps the handles.
        self.sent.setdefault(idem_key, {"id": nid, "body": body})
        return NotificationResult(
            id=self.sent[idem_key]["id"], status="delivered", channel="in_app"
        )

    async def get(self, notification_id: str) -> NotificationResult:
        return NotificationResult(id=notification_id, status="delivered", channel="in_app")

    async def hold(self, notification_id: str, reason: str, idem_key: str) -> NotificationResult:
        return NotificationResult(id=notification_id, status="held")

    async def release(self, notification_id: str, reason: str, idem_key: str) -> NotificationResult:
        return NotificationResult(id=notification_id, status="queued")
