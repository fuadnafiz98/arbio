"""HTTP client for the notification service (plan section 25.4)."""

from typing import Any

from app.ports.http.base import ServiceClient, ServiceUnavailable
from app.ports.notification import NotificationResult, NotificationUnavailable


class NotificationHttp:
    mode = "http"

    def __init__(self, client: ServiceClient):
        self.client = client

    async def _call(self, method: str, path: str, **kwargs: Any) -> NotificationResult:
        try:
            return NotificationResult(**await self.client.request(method, path, **kwargs))
        except ServiceUnavailable as exc:
            raise NotificationUnavailable(str(exc)) from exc

    async def send(self, body: dict[str, Any], idem_key: str) -> NotificationResult:
        return await self._call(
            "POST",
            "/notifications",
            json=body,
            idem_key=idem_key,
            correlation_id=str(body.get("correlation_id") or ""),
        )

    async def get(self, notification_id: str) -> NotificationResult:
        return await self._call("GET", f"/notifications/{notification_id}")

    async def hold(self, notification_id: str, reason: str, idem_key: str) -> NotificationResult:
        return await self._call(
            "POST",
            f"/notifications/{notification_id}/hold",
            json={"reason": reason},
            idem_key=idem_key,
        )

    async def release(self, notification_id: str, reason: str, idem_key: str) -> NotificationResult:
        return await self._call(
            "POST",
            f"/notifications/{notification_id}/release",
            json={"reason": reason},
            idem_key=idem_key,
        )
