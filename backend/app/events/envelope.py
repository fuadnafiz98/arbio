"""The event envelope (plan section 7)."""

from datetime import datetime
from typing import Any, Literal

from pydantic import AwareDatetime, BaseModel, Field

PACK_KINDS = (
    "guest_message",
    "email",
    "phone_call",
    "device_event",
    "cleaning",
    "technician_note",
    "partner_update",
    "automation",
    "arrival",
    "checkout",
    "new_booking",
    "outside_world",
    "review",
)
INTERNAL_KINDS = (
    "finding",
    "timer",
    "ticket_update",
    "fault_update",
    "decision_result",
    "feedback",
    "staff_message",
    "voice_turn",
)
WEBHOOK_KINDS = ("notification_status", "verification_result", "policy_changed")
ALL_KINDS = PACK_KINDS + INTERNAL_KINDS + WEBHOOK_KINDS
EventKind = Literal[ALL_KINDS]  # type: ignore[valid-type]


class Attachment(BaseModel):
    url: str
    mime: str = "image/jpeg"
    description: str | None = None


class EventIn(BaseModel):
    at: AwareDatetime | None = None
    kind: EventKind
    source: str = "api"
    by: str | None = None
    sender_type: str | None = None
    refs: dict[str, Any] = {}
    text: str | None = None
    attachments: list[Attachment] = []
    dedupe_key: str | None = Field(default=None, max_length=300)


class EventAccepted(BaseModel):
    event_id: int
    status: str
    duplicate: bool


def internal(
    kind: str, at: datetime, refs: dict[str, Any], text: str | None = None, *, dedupe: str
) -> EventIn:
    return EventIn(kind=kind, at=at, source="engine", refs=refs, text=text, dedupe_key=dedupe)
