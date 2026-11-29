"""The event envelope (plan section 7)."""

from datetime import datetime
from typing import Any, Literal

from pydantic import AwareDatetime, BaseModel, Field, model_validator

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
    "operational_message",
    "finding",
    "timer",
    "ticket_update",
    "fault_update",
    "decision_result",
    "feedback",
    "staff_message",
    "voice_turn",
    "planning_replan",
)
WEBHOOK_KINDS = ("notification_status", "verification_result", "policy_changed", "booking_updated")
ALL_KINDS = PACK_KINDS + INTERNAL_KINDS + WEBHOOK_KINDS
EventKind = Literal[ALL_KINDS]  # type: ignore[valid-type]


class Attachment(BaseModel):
    url: str
    mime: str = "image/jpeg"
    description: str | None = None


WEBHOOK_KIND_MAP: dict[str, str] = {
    "message.sent_by_person": "staff_message",
    "notification.delivered": "notification_status",
    "notification.read": "notification_status",
    "notification.failed": "notification_status",
    "verification.completed": "verification_result",
    "policy.changed": "policy_changed",
    "booking.updated": "booking_updated",
}


class EventIn(BaseModel):
    at: AwareDatetime | None = None
    kind: EventKind
    queue: Literal["live", "background"] | None = None
    source: str = "api"
    by: str | None = None
    sender_type: str | None = None
    refs: dict[str, Any] = {}
    text: str | None = None
    attachments: list[Attachment] = []
    dedupe_key: str | None = Field(default=None, max_length=300)

    @model_validator(mode="before")
    @classmethod
    def _map_webhook_kind(cls, data: Any) -> Any:
        """Map dot-separated webhook names from section 25.5 to internal event kinds."""
        if not isinstance(data, dict):
            return data
        kind = data.get("kind")
        if kind == "message.inbound":
            sender = (data.get("sender_type") or "").lower()
            mapped = {
                "guest": "guest_message",
                "vendor": "partner_update",
                "partner": "partner_update",
                "staff": "staff_message",
                "email": "email",
            }.get(sender, "guest_message")
            return {**data, "kind": mapped}
        if kind in WEBHOOK_KIND_MAP:
            return {**data, "kind": WEBHOOK_KIND_MAP[kind]}
        return data


class EventAccepted(BaseModel):
    event_id: int
    status: str
    duplicate: bool


def queue_for(ev: EventIn) -> Literal["live", "background"]:
    """Live events vs background findings/learning (plan section 7)."""
    if ev.queue is not None:
        return ev.queue
    if ev.kind == "finding" or ev.source in ("scheduler", "learning"):
        return "background"
    return "live"


def internal(
    kind: str,
    at: datetime,
    refs: dict[str, Any],
    text: str | None = None,
    *,
    dedupe: str,
    queue: Literal["live", "background"] | None = None,
) -> EventIn:
    return EventIn(
        kind=kind, at=at, queue=queue, source="engine", refs=refs, text=text, dedupe_key=dedupe
    )
