from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field


class NotificationRecord(BaseModel):
    """Recorded delivery entry for an emitted operational or guest notification."""

    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    id: str
    channel: str
    recipient: str
    event_type: str
    title: str = ""
    body: str = ""
    payload: dict[str, Any] = Field(default_factory=dict)
    delivered: bool = True
    provider: str = "stub"
    created_at: str


@runtime_checkable
class NotificationPort(Protocol):
    """Port interface for emitting notifications to event buses or external channels."""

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
        """Deliver a notification and return the delivery record."""
        ...

    async def list_recent(self, limit: int = 50) -> list[NotificationRecord]:
        """Return the most recently recorded notification deliveries."""
        ...
