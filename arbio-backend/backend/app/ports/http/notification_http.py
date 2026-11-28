from __future__ import annotations

from typing import Any

import httpx

from apps.api.security import validate_safe_external_url
from backend.app.clock import now_iso
from backend.app.ports.notification import NotificationRecord
from backend.app.settings import get_notification_service_url
from services.interceptor.vault_guard import scrub_object_for_log, scrub_secrets_for_prompt


class NotificationHttpClient:
    """SSRF-validated async HTTP client implementing NotificationPort."""

    def __init__(
        self,
        base_url: str | None = None,
        *,
        timeout_sec: float = 5.0,
        service_token: str | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        raw_url = (base_url if base_url is not None else get_notification_service_url()).strip()
        validated = validate_safe_external_url(raw_url)
        self.base_url = validated.rstrip("/")
        self.timeout_sec = timeout_sec
        self._service_token = service_token
        self._external_client = client is not None
        self._client = client or httpx.AsyncClient(
            base_url=self.base_url,
            timeout=httpx.Timeout(timeout_sec),
            follow_redirects=False,
        )

    def _headers(self) -> dict[str, str]:
        headers = {"Accept": "application/json", "Content-Type": "application/json"}
        if self._service_token:
            headers["X-Service-Token"] = self._service_token
        return headers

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
        url = f"{self.base_url}/v1/notifications"
        validate_safe_external_url(url)
        # Hard Rule 3: Scrub raw secrets before sending to any external notification service.
        safe_title = scrub_secrets_for_prompt(title)
        safe_body = scrub_secrets_for_prompt(body)
        safe_payload = scrub_object_for_log(dict(payload)) if payload else {}
        resp = await self._client.post(
            url,
            headers=self._headers(),
            json={
                "channel": channel,
                "recipient": recipient,
                "eventType": event_type,
                "title": safe_title,
                "body": safe_body,
                "payload": safe_payload,
                "createdAt": now_iso(),
            },
        )
        resp.raise_for_status()
        data = resp.json()
        return NotificationRecord.model_validate(
            {
                "id": data.get("id", "ntf-http"),
                "channel": data.get("channel", channel),
                "recipient": data.get("recipient", recipient),
                "event_type": data.get("event_type", data.get("eventType", event_type)),
                "title": data.get("title", safe_title),
                "body": data.get("body", safe_body),
                "payload": data.get("payload", safe_payload),
                "delivered": data.get("delivered", True),
                "provider": data.get("provider", "http"),
                "created_at": data.get("created_at", data.get("createdAt", now_iso())),
            }
        )

    async def list_recent(self, limit: int = 50) -> list[NotificationRecord]:
        url = f"{self.base_url}/v1/notifications/recent"
        validate_safe_external_url(url)
        resp = await self._client.get(
            url,
            headers=self._headers(),
            params={"limit": max(1, int(limit))},
        )
        resp.raise_for_status()
        items = resp.json()
        if not isinstance(items, list):
            return []
        return [NotificationRecord.model_validate(item) for item in items]

    async def aclose(self) -> None:
        if not self._external_client:
            await self._client.aclose()

    async def __aenter__(self) -> NotificationHttpClient:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.aclose()
