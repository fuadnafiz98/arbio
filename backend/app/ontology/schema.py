"""Pydantic schemas for the Operational Auto-Ontology."""

from typing import Any, Literal

from pydantic import BaseModel, Field

OntologyKind = Literal["predicate", "system", "edge"]
OntologyStatus = Literal["draft", "certified", "disputed", "retired"]
ValueType = Literal["bool", "enum", "number", "duration", "text", "fact_status"]
ResolverKind = Literal["core_code", "fact_store", "unit_field", "observation_enum", "snapshot_fact"]
ScopeLevel = Literal["unit", "building", "property", "city", "reservation", "case", "org"]
Visibility = Literal["guest", "admin", "vendor", "property_manager"]
SystemScopeType = Literal["city", "property", "building", "unit"]
SystemKind = Literal[
    "heating",
    "hot_water",
    "boiler",
    "smart_lock",
    "building_door",
    "wifi",
    "appliance",
    "lift",
]
OwnerParty = Literal["arbio", "building_management", "owner", "vendor", "provider"]
EdgeFromType = Literal["situation", "fault_family", "symptom", "stay_change", "system", "event"]
EdgeRelation = Literal[
    "owned_by",
    "requires_trade",
    "forbids_party",
    "requires_consent",
    "requires_proof",
    "blocks_ticket",
    "mutates_ticket",
    "spawns_ticket",
    "holds_message",
    "impacts_scope",
    "re_ranks_scope",
    "guest_action",
    "never_guest_action",
]


class PredicateIn(BaseModel):
    slug: str = Field(min_length=2, max_length=120)
    value_type: ValueType = "text"
    allowed_values: list[Any] | None = None
    resolver_kind: ResolverKind = "fact_store"
    resolver_spec: dict[str, Any] = Field(default_factory=dict)
    scope_level: ScopeLevel = "unit"
    visibility: Visibility = "admin"
    status: OntologyStatus = "draft"
    evidence: list[dict[str, Any]] = Field(default_factory=list)


class SystemIn(BaseModel):
    scope_type: SystemScopeType
    scope_id: str = Field(min_length=2, max_length=120)
    system_kind: SystemKind
    owner_party: OwnerParty
    owner_ref: str | None = None
    hard_no_touch: bool = False
    preferred_trade: str | None = None
    preferred_vendor_id: int | None = None
    preferred_vendor_name: str | None = None
    attributes: dict[str, Any] = Field(default_factory=dict)
    status: OntologyStatus = "draft"
    evidence: list[dict[str, Any]] = Field(default_factory=list)


class EdgeIn(BaseModel):
    from_type: EdgeFromType
    from_key: str = Field(min_length=2, max_length=160)
    relation: EdgeRelation
    to_type: str = Field(min_length=2, max_length=80)
    to_key: str = Field(min_length=1, max_length=160)
    scope_type: SystemScopeType | None = None
    scope_id: str | None = None
    conditions: dict[str, Any] = Field(default_factory=dict)
    params: dict[str, Any] = Field(default_factory=dict)
    status: OntologyStatus = "draft"
    evidence: list[dict[str, Any]] = Field(default_factory=list)


class CertifyIn(BaseModel):
    action: Literal["certify", "retire"] = "certify"
    patch: dict[str, Any] = Field(default_factory=dict)
    note: str | None = Field(default=None, max_length=2000)
    winning_value: str | None = Field(default=None, max_length=500)
    winning_source_ref: str | None = Field(default=None, max_length=200)
    subject: str | None = Field(default=None, max_length=120)


class DiscoverIn(BaseModel):
    sources: list[str] = Field(default_factory=lambda: ["all"])


class DiscoveryBundle(BaseModel):
    predicates: list[PredicateIn] = Field(default_factory=list)
    systems: list[SystemIn] = Field(default_factory=list)
    edges: list[EdgeIn] = Field(default_factory=list)


class OntologyLearnIn(BaseModel):
    case_id: int | None = None
    playbook_id: str | None = None
    step: str | None = None
    situation_type: str | None = None
    reason: str = "open_lane_closed"
    note: str = ""
    evidence_decision_ids: list[int] = Field(default_factory=list)
    tool: str | None = None


class PairedRuleDraft(BaseModel):
    playbook_id: str | None = None
    step: str | None = None
    kind: Literal["gather", "require", "never", "do", "say", "wait", "escalate", "done", "rank"] = (
        "say"
    )
    priority: int = Field(default=55, ge=0, le=1000)
    when: dict[str, Any] = Field(default_factory=dict)
    then: dict[str, Any] = Field(default_factory=dict)
    why: str = ""


class PairedLearnProposal(BaseModel):
    predicate: PredicateIn | None = None
    edge: EdgeIn | None = None
    rule: PairedRuleDraft | None = None
