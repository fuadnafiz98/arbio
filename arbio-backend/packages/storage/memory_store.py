from __future__ import annotations

from dataclasses import dataclass, field

from packages.domain.models import (
    AccessCode,
    AgentTrace,
    ArbioUnit,
    BatonFact,
    CalendarHold,
    CallEvent,
    CallSession,
    CaseRecord,
    Conversation,
    FieldJob,
    Grant,
    GuestConsent,
    KnowledgeEntry,
    OcelEvent,
    OpsEmail,
    OwedItem,
    OwnerApproval,
    OwnerConsent,
    OwnerMessage,
    PersonRecord,
    PropertyLayer,
    Reservation,
    SituationRecord,
    SmartLockDevice,
    VaultCredential,
)


@dataclass
class MemoryStore:
    """In-memory operational and analytical mirror backing BatonRepository."""

    snapshot_at: str = "2026-11-28T10:00:00+01:00"
    properties: dict[str, PropertyLayer] = field(default_factory=dict)
    units: dict[str, ArbioUnit] = field(default_factory=dict)
    smart_locks: dict[str, SmartLockDevice] = field(default_factory=dict)
    access_codes: dict[str, AccessCode] = field(default_factory=dict)
    vault_credentials: dict[str, VaultCredential] = field(default_factory=dict)
    reservations: dict[str, Reservation] = field(default_factory=dict)
    conversations: dict[str, Conversation] = field(default_factory=dict)
    cases: dict[str, CaseRecord] = field(default_factory=dict)
    owed_items: dict[str, OwedItem] = field(default_factory=dict)
    guest_consents: dict[str, GuestConsent] = field(default_factory=dict)
    grants: dict[str, Grant] = field(default_factory=dict)
    owner_consents: dict[str, OwnerConsent] = field(default_factory=dict)
    calendar_holds: dict[str, CalendarHold] = field(default_factory=dict)
    jobs: dict[int, FieldJob] = field(default_factory=dict)
    knowledge: dict[str, KnowledgeEntry] = field(default_factory=dict)
    people: dict[str, PersonRecord] = field(default_factory=dict)
    emails: dict[str, OpsEmail] = field(default_factory=dict)
    situations: dict[str, SituationRecord] = field(default_factory=dict)
    owner_approvals: dict[str, OwnerApproval] = field(default_factory=dict)
    owner_messages: list[OwnerMessage] = field(default_factory=list)
    call_sessions: dict[str, CallSession] = field(default_factory=dict)
    call_events: dict[str, list[CallEvent]] = field(default_factory=dict)
    ocel_events: list[OcelEvent] = field(default_factory=list)
    agent_traces: list[AgentTrace] = field(default_factory=list)
    facts: dict[str, BatonFact] = field(default_factory=dict)
    ocel_seq: int = 0
    call_event_seq: int = 0
    seeded: bool = False

    def clear(self) -> None:
        self.properties.clear()
        self.units.clear()
        self.smart_locks.clear()
        self.access_codes.clear()
        self.vault_credentials.clear()
        self.reservations.clear()
        self.conversations.clear()
        self.cases.clear()
        self.owed_items.clear()
        self.guest_consents.clear()
        self.grants.clear()
        self.owner_consents.clear()
        self.calendar_holds.clear()
        self.jobs.clear()
        self.knowledge.clear()
        self.people.clear()
        self.emails.clear()
        self.situations.clear()
        self.owner_approvals.clear()
        self.owner_messages.clear()
        self.call_sessions.clear()
        self.call_events.clear()
        self.ocel_events.clear()
        self.agent_traces.clear()
        self.facts.clear()
        self.ocel_seq = 0
        self.call_event_seq = 0
        self.seeded = False
