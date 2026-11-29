"""The fact vocabulary shared by rules, playbooks, and ranking (plan section 15).

Core facts are defined here in code. Rules may also test any row of the ``facts`` table
by attribute and status using ``{"fact_attr": ..., "status": ..., "is": ...}``, and a
playbook body may declare extra observations with fixed allowed values.
"""

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class FactDef:
    name: str
    type: str  # bool | number | duration | enum | fact_status
    source: str
    allowed_values: tuple[Any, ...] | None = None
    observation: bool = False  # filled from free text by routing's single model call

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "type": self.type,
            "allowed_values": list(self.allowed_values)
            if self.allowed_values is not None
            else None,
            "source": self.source,
            "observation": self.observation,
        }


FACT_STATUSES = ("confirmed", "conflicting", "claimed", "unknown")
DECISION_STATES = ("none", "pending", "granted", "refused")
STAY_PHASES = ("before_arrival", "during_stay", "after_stay")
FAULT_KINDS = ("fault", "planned_work", "access_change")

CORE_FACTS: tuple[FactDef, ...] = (
    # Lock
    FactDef("lock.reachable", "bool", "lock_adapter", (True, False)),
    FactDef("lock.battery_pct", "number", "lock_adapter"),
    FactDef("lock.opened", "bool", "device_events", (True, False)),
    # Guest
    FactDef("guest.verified", "bool", "auth_port", (True, False)),
    FactDef("guest.at_door", "bool", "device_or_observation", (True, False), observation=True),
    FactDef("guest.says_fixed", "bool", "observation", (True, False), observation=True),
    FactDef("guest.asks_for_person", "bool", "observation", (True, False), observation=True),
    FactDef("guest.reports_new_eta", "bool", "observation", (True, False), observation=True),
    FactDef("guest.review_threat", "bool", "observation", (True, False), observation=True),
    # Backup key / credentials
    FactDef("backup_key.code_status", "fact_status", "fact_store", FACT_STATUSES),
    FactDef("backup_key.sent", "bool", "messages", (True, False)),
    FactDef("door_code.sent", "bool", "messages", (True, False)),
    # Stay
    FactDef("stay.minutes_to_arrival", "duration", "reservation_clock"),
    FactDef("stay.guest_in_flat", "bool", "reservation_clock", (True, False)),
    FactDef("stay.phase", "enum", "reservation_clock", STAY_PHASES),
    FactDef("stay.ended", "bool", "reservation_clock", (True, False)),
    FactDef("stay.double_booked", "bool", "reservations", (True, False)),
    FactDef("stay.unpaid", "bool", "reservations", (True, False)),
    # Fault
    FactDef("fault.open_in_building", "bool", "faults", (True, False)),
    FactDef("fault.eta_status", "fact_status", "faults", ("confirmed", "claimed", "unknown")),
    FactDef("fault.status", "enum", "faults", ("open", "closed")),
    FactDef("fault.kind", "enum", "faults", FAULT_KINDS),
    FactDef("fault.impact_count", "number", "impacts"),
    FactDef("fault.owner_is_building", "bool", "faults", (True, False)),
    # Decisions & consents
    FactDef("decision.move", "enum", "tickets", DECISION_STATES),
    FactDef("decision.money", "enum", "tickets", DECISION_STATES),
    FactDef("decision.vendor_cost", "enum", "tickets", DECISION_STATES),
    FactDef("decision.choice", "enum", "tickets", DECISION_STATES),
    FactDef("guest_consent.entry", "enum", "tickets", DECISION_STATES),
    FactDef("guest_consent.move", "enum", "tickets", DECISION_STATES),
    FactDef("guest_consent.cancel", "enum", "tickets", DECISION_STATES),
    FactDef("owner_consent", "enum", "tickets", DECISION_STATES),
    # Resources & jobs
    FactDef("hold.placed", "bool", "holds", (True, False)),
    FactDef("flat.empty", "bool", "reservations", (True, False)),
    FactDef("job.battery_open", "bool", "tickets", (True, False)),
    FactDef("job.battery_proven", "bool", "tickets", (True, False)),
    FactDef("job.fact_check_open", "bool", "tickets", (True, False)),
    FactDef("job.return_key_open", "bool", "tickets", (True, False)),
    FactDef("job.on_site_open", "bool", "tickets", (True, False)),
    FactDef("vendor.available", "bool", "vendors", (True, False)),
    # Session / need
    FactDef("step.turns", "number", "session"),
    FactDef("need.minutes_open", "duration", "session"),
    FactDef("need.reopened", "number", "needs"),
    FactDef("need.guest_told", "bool", "messages", (True, False)),
    # Case & ranking signals
    FactDef("case.danger", "bool", "routing", (True, False)),
    FactDef("case.health", "bool", "routing", (True, False)),
    FactDef("case.vulnerable", "bool", "routing", (True, False)),
    FactDef("case.nowhere_to_sleep", "bool", "routing", (True, False)),
    FactDef("case.no_access", "bool", "routing", (True, False)),
    FactDef("case.unanswered_messages", "number", "messages"),
    FactDef("case.minutes_to_deadline", "duration", "cases"),
    FactDef("case.minutes_overdue", "duration", "cases"),
    FactDef("case.guest_waiting_minutes", "duration", "cases"),
    FactDef("case.money_at_risk_eur", "number", "reservations"),
    # Ticket ranking signals
    FactDef("ticket.minutes_to_due", "duration", "tickets"),
    FactDef("ticket.minutes_to_answer", "duration", "tickets"),
    FactDef("ticket.dependents_count", "number", "tickets"),
)

VOCABULARY: dict[str, FactDef] = {f.name: f for f in CORE_FACTS}


def is_known_fact(
    name: str,
    extra_observations: dict[str, list[Any]] | None = None,
    ontology_predicates: dict[str, Any] | set[str] | None = None,
) -> bool:
    if name in VOCABULARY:
        return True
    if extra_observations and name in extra_observations:
        return True
    if ontology_predicates and name in ontology_predicates:
        return True
    return False


def observation_facts(
    extra_observations: dict[str, list[Any]] | None = None,
    ontology_predicates: dict[str, dict[str, Any]] | None = None,
) -> dict[str, list[Any]]:
    out: dict[str, list[Any]] = {
        f.name: list(f.allowed_values)
        for f in CORE_FACTS
        if f.observation and f.allowed_values is not None
    }
    if extra_observations:
        for k, vals in extra_observations.items():
            out[k] = list(vals)
    if ontology_predicates:
        for slug, pred in ontology_predicates.items():
            if pred.get("resolver_kind") == "observation_enum":
                vals = pred.get("allowed_values")
                if vals:
                    out[slug] = list(vals)
                elif pred.get("value_type") == "bool":
                    out[slug] = [True, False]
    return out


def vocabulary_list(
    ontology_predicates: dict[str, dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    items = [f.as_dict() for f in CORE_FACTS]
    if ontology_predicates:
        seen = {i["name"] for i in items}
        for slug, pred in sorted(ontology_predicates.items()):
            if slug in seen:
                continue
            items.append(
                {
                    "name": slug,
                    "type": pred.get("value_type", "text"),
                    "allowed_values": pred.get("allowed_values"),
                    "source": f"ontology:{pred.get('resolver_kind', 'fact_store')}",
                    "observation": pred.get("resolver_kind") == "observation_enum",
                    "ontology_id": pred.get("id"),
                    "status": pred.get("status", "certified"),
                }
            )
    return items
