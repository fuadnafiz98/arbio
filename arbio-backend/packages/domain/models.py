from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def to_camel(string: str) -> str:
    parts = string.split("_")
    return parts[0] + "".join(w.capitalize() for w in parts[1:])


class CamelModel(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        extra="allow",
    )


# ---------------------------------------------------------------------------
# Enums / Literal Types (matching arbio-ui/apps/web/src/data/types.ts + Baton)
# ---------------------------------------------------------------------------
CaseScope = Literal["reservation", "unit", "building", "property", "multi"]
CasePriority = Literal["urgent", "high", "medium", "low"]
CaseStatus = Literal[
    "open",
    "waiting_team",
    "waiting_owner",
    "waiting_guest",
    "resolved",
    "closed_unresolved",
]
TeamName = Literal[
    "Guest Communication",
    "Property Management",
    "Cleaning Partner",
    "Maintenance",
    "Guest Experience",
    "Central Ops",
    "FinOps",
]
MessageModality = Literal[
    "text",
    "photo",
    "voice_note",
    "audio_call_transcript",
    "video_call_transcript",
    "system_button",
]
AuthorKind = Literal["guest", "auto_reply", "agent", "human_staff", "system"]
DeliveryStatus = Literal[
    "draft",
    "queued",
    "submitted",
    "delivered",
    "guest_acknowledged",
    "failed",
    "delivery_unknown",
]
CallKind = Literal["ai_voice", "ai_video", "human_audio", "human_video", "outbound_partner"]
CallStatus = Literal[
    "ringing",
    "connecting",
    "active_ai",
    "handoff_ringing",
    "active_human",
    "declined",
    "missed",
    "ended",
    "dropped",
]


# ---------------------------------------------------------------------------
# Property Hierarchy & Units
# ---------------------------------------------------------------------------
class PropertyLayer(CamelModel):
    resource_id: str
    pms_id: str
    parent_pms_id: str | None = None
    layer: Literal["city", "property", "building"]
    name: str
    raw_json: dict[str, Any] = Field(default_factory=dict)


class WifiInfo(CamelModel):
    network_name: str | None = None
    ssid: str | None = None
    password: str | None = None
    notes: str | None = None


class CheckInStep(CamelModel):
    layer: str = "unit"
    title: str
    instructions: str
    smart_lock_resource_id: str | None = None
    code: str | None = None


class AmenityItem(CamelModel):
    name: str
    status: str = "working"
    notes: str | None = None


class ArbioUnit(CamelModel):
    resource_id: str
    pms_id: str = ""
    parent_pms_id: str = ""
    name: str
    headline: str = ""
    sku: str = ""
    city: str
    property_name: str = ""
    building_name: str = ""
    address: str | dict[str, Any] = ""
    bedrooms: int = 0
    bathrooms: int = 1
    max_occupancy: int = 2
    avg_rating: float = 0.0
    floor: int = 0
    area: float = 0.0
    location_in_building: str = ""
    max_pets_allowed: int = 0
    max_infants_allowed: int = 0
    wifi: WifiInfo | None = None
    check_in_steps: list[CheckInStep] = Field(default_factory=list)
    lock_ids: list[str] = Field(default_factory=list)
    amenities: list[AmenityItem] = Field(default_factory=list)
    house_rules: dict[str, Any] = Field(default_factory=dict)
    operational_notes: str = ""
    raw_json: dict[str, Any] = Field(default_factory=dict, exclude=True)


# ---------------------------------------------------------------------------
# Smart Locks & Vaulted Credentials (Hard Rule 3)
# ---------------------------------------------------------------------------
class SmartLockDevice(CamelModel):
    resource_id: str
    unit_resource_id: str | None = None
    building_id: str | None = None
    provider: str = "nuki"
    external_id: str = ""
    name: str
    type: str = "smart_lock"
    device_kind: str = "door_lock"
    has_keypad: bool = True
    status: str = "online"
    battery_level: int | None = None
    lock_state: str | None = None
    last_seen_at: str = Field(default_factory=utc_now_iso)


class AccessCode(CamelModel):
    resource_id: str
    smart_lock_resource_id: str
    reservation_resource_id: str
    code: str  # Masked/vault-handle in AI/public views; resolved only on authorized guest delivery
    valid_from: str = ""
    valid_until: str = ""
    status: str = "active"


class VaultCredential(CamelModel):
    vault_handle: str
    kind: Literal["access_code", "keybox", "door_code", "pickup_code", "wifi_password"]
    resource_id: str
    reservation_resource_id: str | None = None
    secret_value: str
    secret_hash: str
    valid_from: str | None = None
    valid_until: str | None = None
    status: str = "active"
    description: str = ""


# ---------------------------------------------------------------------------
# Reservations
# ---------------------------------------------------------------------------
class GuestComposition(CamelModel):
    number_of_guests: int = 1
    adults: int = 1
    children: int = 0
    infants: int = 0
    pets: int = 0


class GuestInfo(CamelModel):
    full_name: str
    email: str = ""
    phone: str = ""
    country: str = ""
    preferred_language: str = "en"
    composition: GuestComposition = Field(default_factory=GuestComposition)


class Reservation(CamelModel):
    resource_id: str
    unit_resource_id: str
    listing_name: str = ""
    channel_name: str = "direct"
    lifecycle_state: str = "confirmed"
    payment_state: str = "paid"
    arrival_date: str
    departure_date: str
    check_in_time: str = "15:00"
    check_out_time: str = "10:00"
    total_price: float = 0.0
    total_paid: float = 0.0
    guest: GuestInfo
    guest_notes: str | None = None
    invoice_to: str | None = None
    nightly_rate: float | None = None
    extras: list[Any] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Messaging, Attachments, Decision Scores & Claim Checks
# ---------------------------------------------------------------------------
class MessageAttachment(CamelModel):
    id: str
    kind: Literal["image", "audio", "video_keyframe", "document"]
    url: str
    mime_type: str
    filename: str | None = None
    duration_ms: int | None = None
    transcript: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class ClaimCheckResult(CamelModel):
    passed: bool = True
    blocked: bool = False
    warnings: list[str] = Field(default_factory=list)
    refused_reasons: list[str] = Field(default_factory=list)
    licensed_refs: list[str] = Field(default_factory=list)
    extracted_claims: list[str] = Field(default_factory=list)
    extracted_promises: list[dict[str, Any]] = Field(default_factory=list)
    vault_handles_swapped: list[str] = Field(default_factory=list)


class DecisionScores(CamelModel):
    # All 13 core Baton decision concepts + optional photo/evidence scores
    health_or_danger: float = 0.0
    needs_action: float = 0.0
    entry_restriction: float = 0.0
    human_requested: float = 0.0
    guest_distress: float = 0.0
    relocation_signal: float = 0.0
    refund_or_compensation: float = 0.0
    access_blocked: float = 0.0
    cleanliness_issue: float = 0.0
    heating_or_utility_fault: float = 0.0
    noise_or_neighbor: float = 0.0
    situation_type: str = "general_inquiry"
    urgency: float = 0.0
    photo_evidence: dict[str, float] = Field(default_factory=dict)
    raw: dict[str, Any] = Field(default_factory=dict)
    model: str = "gemini-decision-1"
    latency_ms: int = 0


class ChatMessage(CamelModel):
    id: str
    conversation_id: str = ""
    reservation_resource_id: str = ""
    body: str
    is_incoming: bool
    direction: Literal["incoming", "outgoing"] = "incoming"
    modality: MessageModality = "text"
    author_kind: AuthorKind = "guest"
    sent_by: str | None = None
    language: str = "en"
    attachments: list[MessageAttachment] = Field(default_factory=list)
    claim_check: ClaimCheckResult | None = None
    decision_scores: DecisionScores | None = None
    delivery_status: DeliveryStatus = "delivered"
    supersedes_msg_id: str | None = None
    sent_at: str = Field(default_factory=utc_now_iso)
    delivered_at: str | None = None
    acknowledged_at: str | None = None


class Conversation(CamelModel):
    id: str
    reservation_resource_id: str
    channel: str = "airbnb"
    recipient_name: str
    has_unread_messages: bool = False
    speaker: str = "agent"
    speaker_locked_until: str | None = None
    speaker_pinned: bool = False
    latest_interaction_id: str | None = None
    latest_activity_at: str = Field(default_factory=utc_now_iso)
    messages: list[ChatMessage] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Unified Call Sessions & Events
# ---------------------------------------------------------------------------
class CallSession(CamelModel):
    id: str
    conversation_id: str
    reservation_resource_id: str
    case_id: str | None = None
    call_kind: CallKind = "ai_voice"
    initiated_by: Literal["guest", "operator", "agent"] = "guest"
    transport: Literal["ws_relay", "webrtc", "vonage_pstn"] = "ws_relay"
    provider: str = "gemini_live"
    model: str = "gemini-3.8-live-extended-thinking"
    status: CallStatus = "connecting"
    camera_enabled: bool = False
    language: str = "en"
    translate_target_language: str | None = None
    operator_id: str | None = None
    external_call_uuid: str | None = None
    recording_disclosed: bool = True
    recording_url: str | None = None
    keyframe_count: int = 0
    duration_sec: int | None = None
    summary: str | None = None
    started_at: str = Field(default_factory=utc_now_iso)
    answered_at: str | None = None
    ended_at: str | None = None


class CallEvent(CamelModel):
    id: int | None = None
    session_id: str
    seq: int
    kind: Literal[
        "ringing",
        "answered",
        "turn_final",
        "tool_call",
        "tool_result",
        "video_keyframe",
        "decision_score",
        "handoff",
        "claim_guard",
        "translation",
    ]
    speaker: Literal["guest", "ai", "human_staff", "partner", "system"] = "system"
    text: str = ""
    media_url: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
    created_at: str = Field(default_factory=utc_now_iso)


# ---------------------------------------------------------------------------
# Cases, Ledger, Consents, Grants, Holds, Jobs, Knowledge, People, Emails
# ---------------------------------------------------------------------------
class CaseTask(CamelModel):
    id: str
    title: str
    team: TeamName = "Guest Communication"
    assignee: str | None = None
    done: bool = False
    due_label: str = "Today"


class CaseTimelineItem(CamelModel):
    id: str
    at: str
    actor: str
    kind: Literal["system", "guest", "team", "device", "owner"] = "system"
    text: str


class Hypothesis(CamelModel):
    id: str
    statement: str
    confidence: float = 0.5
    evidence_refs: list[str] = Field(default_factory=list)
    status: Literal["active", "confirmed", "refuted"] = "active"


class CaseRecord(CamelModel):
    id: str
    situation_id: str | None = None
    title: str
    summary: str
    scope: CaseScope = "reservation"
    priority: CasePriority = "medium"
    status: CaseStatus = "open"
    city: str = "Berlin"
    unit_resource_ids: list[str] = Field(default_factory=list)
    reservation_resource_ids: list[str] = Field(default_factory=list)
    owner_team: TeamName = "Guest Communication"
    accountable_lead: str = "Lena Richter"
    behind_person: str = "Miriam Koch"
    sla_label: str = "High · Within 2h"
    guest_facing_status: str = ""
    contradiction: str | None = None
    ai_next_move: str = ""
    ai_draft_reply: str = ""
    safety_checks: list[str] = Field(default_factory=list)
    hypotheses: list[Hypothesis] = Field(default_factory=list)
    tasks: list[CaseTask] = Field(default_factory=list)
    timeline: list[CaseTimelineItem] = Field(default_factory=list)
    cumulative_spend_eur: float = 0.0
    latest_interaction_id: str | None = None
    file_version: int = 1
    replayed_count: int = 0
    opened_at: str = Field(default_factory=utc_now_iso)
    updated_at: str = Field(default_factory=utc_now_iso)


class OwedItem(CamelModel):
    id: str
    dedupe_key: str
    case_id: str
    kind: str = "promise"
    owner: str
    behind: str = "Miriam Koch"
    owed_to: str
    summary: str
    check_at: str
    due_at: str
    released_by: str
    status: Literal["open", "at_risk", "released", "renegotiated", "broken", "void"] = "open"
    created_at: str = Field(default_factory=utc_now_iso)


class GuestConsent(CamelModel):
    id: str
    reservation_resource_id: str
    case_id: str | None = None
    kind: Literal["entry", "move", "fallback_booking", "contact"]
    window_from: str | None = None
    window_to: str | None = None
    attended_only: bool = False
    terms_summary: str
    source_kind: Literal["button", "read_back_confirmed"] = "button"
    source_message_id: str | None = None
    status: Literal["granted", "consumed", "withdrawn", "expired"] = "granted"
    created_at: str = Field(default_factory=utc_now_iso)


class Grant(CamelModel):
    id: str
    case_id: str
    category: str
    tier: str = "pm"
    params_hash: str
    ceiling_eur: float | None = None
    spent_eur: float = 0.0
    approver: str
    expires_at: str
    status: Literal["issued", "armed", "consumed", "expired", "revoked"] = "issued"
    created_at: str = Field(default_factory=utc_now_iso)


class OwnerConsent(CamelModel):
    id: str
    owner_id: str
    case_id: str | None = None
    covers_scope: str
    ceiling_eur: float | None = None
    how: Literal["call", "written"] = "written"
    obtained_by: str  # Must be property_management_de or property_management_at
    status: Literal["pending", "given", "refused", "stale"] = "pending"
    created_at: str = Field(default_factory=utc_now_iso)


class CalendarHold(CamelModel):
    id: str
    unit_resource_id: str
    case_id: str
    start_date: str
    end_date: str
    status: Literal["active", "converted", "released", "conflict"] = "active"
    created_at: str = Field(default_factory=utc_now_iso)


class FieldJob(CamelModel):
    job_id: int
    purpose_key: str | None = None
    listing_external_id: str = ""
    unit_resource_id: str
    reservation_resource_id: str | None = None
    name: str
    department: str
    status: str
    status_name: str
    scheduled_date: str | None = None
    scheduled_time: str | None = None
    finished_at: str | None = None
    assignees: list[str] = Field(default_factory=list)
    notes: str | None = None
    checklist: list[dict[str, Any]] = Field(default_factory=list)
    already_checked: list[str] = Field(default_factory=list)
    blocker: str | None = None
    offer_generation: int = 1


class KnowledgeEntry(CamelModel):
    resource_id: str
    status: str = "published"
    ai_eligible: bool = True
    title: str
    tags: list[str] = Field(default_factory=list)
    body_markdown: str = ""
    created_by: str | None = None
    created_at: str = Field(default_factory=utc_now_iso)
    links: list[dict[str, Any]] = Field(default_factory=list)


class PersonRecord(CamelModel):
    id: str = Field(alias="_id")
    type: str
    name: str
    description: str | None = None
    parent: str | None = None
    attributes: dict[str, Any] = Field(default_factory=dict)
    contacts: list[dict[str, Any]] = Field(default_factory=list)
    status: str = "active"


class OpsEmail(CamelModel):
    id: str
    received_at: str
    from_: dict[str, str] = Field(alias="from")
    to: list[str] = Field(default_factory=list)
    subject: str
    body: str
    attachments: list[str] = Field(default_factory=list)
    read: bool = False
    mailbox: str = "ops@arbio.example"


class SituationEvent(CamelModel):
    at: str
    kind: str
    by: str
    text: str
    refs: dict[str, Any] = Field(default_factory=dict)


class SituationRecord(CamelModel):
    id: str
    title: str
    what_is_going_on: str
    refs: dict[str, Any] = Field(default_factory=dict)
    what_can_still_happen: list[SituationEvent] = Field(default_factory=list)


class OwnerApproval(CamelModel):
    id: str
    owner_name: str
    owner_contact: str
    property_manager: str
    property_name: str
    unit_resource_id: str
    unit_name: str
    case_id: str
    title: str
    vendor: str
    amount_eur: float
    budget_limit_eur: float
    summary: str
    quote_ref: str | None = None
    status: Literal["pending", "approved", "call_requested", "declined"] = "pending"
    created_at: str = Field(default_factory=utc_now_iso)
    decision_note: str | None = None


class OwnerMessage(CamelModel):
    id: str
    owner_name: str
    sender: Literal["pm", "owner"]
    sender_name: str
    body: str
    sent_at: str = Field(default_factory=utc_now_iso)


# ---------------------------------------------------------------------------
# ClickHouse OLAP & Observability Models
# ---------------------------------------------------------------------------
class OcelEvent(CamelModel):
    seq: int = 0
    event_at: str = Field(default_factory=utc_now_iso)
    event_type: str
    actor: str = "system"
    modality: str = "system"
    trace_id: str = ""
    case_id: str = ""
    reservation_id: str = ""
    unit_id: str = ""
    object_types: list[str] = Field(default_factory=list)
    object_ids: list[str] = Field(default_factory=list)
    data: dict[str, Any] = Field(default_factory=dict)


class AgentTrace(CamelModel):
    ts: str = Field(default_factory=utc_now_iso)
    run_id: str = "live"
    arm: str = "live"
    situation_id: str = ""
    case_id: str = ""
    reservation_id: str = ""
    provider: str
    model: str
    operation: str
    guest_language: str = "en"
    latency_ms: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    decision_concept: str = ""
    decision_prob: float | None = None
    frame_outcome: str = "executed"


class BatonFact(CamelModel):
    fact_id: str
    subject_id: str
    attribute: str
    value: str
    is_credential: int = 0
    valid_from: str = Field(default_factory=utc_now_iso)
    valid_to: str | None = None
    learned_at: str = Field(default_factory=utc_now_iso)
    source_kind: str = "unit_field"
    source_ref: str = ""
    status: Literal["current", "closed", "disputed"] = "current"


# ---------------------------------------------------------------------------
# Action, Frame, Copilot & Bootstrap Contracts
# ---------------------------------------------------------------------------
class ActionProposal(CamelModel):
    action_name: str
    params: dict[str, Any] = Field(default_factory=dict)
    case_id: str | None = None
    reservation_id: str | None = None
    unit_id: str | None = None
    caller_role: str = "agent"
    caller_team: str | None = None
    audience: Literal["guest", "staff", "owner", "partner", "internal"] = "guest"
    estimated_cost_eur: float = 0.0
    requires_entry: bool = False
    idempotency_key: str | None = None


class FrameDecision(CamelModel):
    allowed: bool
    outcome: Literal[
        "executed",
        "voi_suppressed",
        "claim_refused",
        "card_raised",
        "rule_blocked",
        "consent_required",
        "aikido_blocked",
    ]
    action_name: str
    step_failed: int | None = None
    hard_rule: str | None = None
    reason: str = ""
    result: dict[str, Any] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)


class CopilotCard(CamelModel):
    conversation_id: str
    case_id: str | None = None
    owed: list[str] = Field(default_factory=list)
    do_next: list[str] = Field(default_factory=list)
    dont: list[str] = Field(default_factory=list)
    draft_reply: str = ""
    warnings: list[str] = Field(default_factory=list)
    language: str = "en"
    updated_at: str = Field(default_factory=utc_now_iso)


class BootstrapPayload(CamelModel):
    snapshot_at: str
    units: list[ArbioUnit]
    smart_locks: list[SmartLockDevice]
    access_codes: list[AccessCode]
    reservations: list[Reservation]
    conversations: list[Conversation]
    jobs: list[FieldJob]
    knowledge: list[KnowledgeEntry]
    people: list[PersonRecord]
    emails: list[OpsEmail]
    situations: list[SituationRecord]
    cases: list[CaseRecord]
    owner_approvals: list[OwnerApproval]
    owner_messages: list[OwnerMessage]
    active_calls: list[CallSession] = Field(default_factory=list)
