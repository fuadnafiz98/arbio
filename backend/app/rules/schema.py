"""Rule schema and code validation (plan section 15).

A condition is ``all_of``, ``any_of`` or ``not`` over leaf terms of the form:
- ``{"fact": "...", "is"|"in"|"lt"|"gt"|"lte"|"gte": ...}``
- ``{"fact_attr": "...", "status": "confirmed", "is"|"in"|"lt"|"gt"|"lte"|"gte": ...}``

There is no expression language to parse. Validation checks:
1. Only known facts, tools, and steps.
2. No conflict with an active rule in the same step (same condition with a different outcome).
3. No conflict with a hard rule (safety limits cannot be bypassed by rules).
"""

import json
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.rules.vocabulary import FACT_STATUSES, is_known_fact
from app.tools.names import ALL_TOOLS, READ_TOOLS

RULE_KINDS = (
    "gather",
    "require",
    "never",
    "do",
    "say",
    "wait",
    "escalate",
    "done",
    "rank",
)
RuleKind = Literal["gather", "require", "never", "do", "say", "wait", "escalate", "done", "rank"]
RuleStatus = Literal["draft", "shadow", "active", "retired"]

COMPARATORS = ("is", "in", "lt", "gt", "lte", "gte")
BUILDING_HEATING_WORDS = (
    "boiler room",
    "central heating",
    "zentralheizung",
    "building heating",
    "lift",
    "building wiring",
)


class RuleIn(BaseModel):
    playbook_id: str | None = None
    step: str | None = None
    kind: RuleKind
    priority: int = Field(default=50, ge=0, le=1000)
    when: dict[str, Any] = Field(default_factory=dict)
    then: dict[str, Any] = Field(default_factory=dict)
    why: str = ""
    evidence: list[int] = Field(default_factory=list)
    ontology_predicate_id: int | None = None


def _walk_condition(
    node: Any,
    errors: list[str],
    *,
    path: str = "when",
    extra_obs: dict[str, list[Any]] | None = None,
    ontology_predicates: dict[str, Any] | set[str] | None = None,
) -> None:
    if not isinstance(node, dict):
        errors.append(f"{path}: condition must be an object")
        return
    if not node:
        return  # empty dict means "always"
    if "all_of" in node:
        items = node["all_of"]
        if not isinstance(items, list) or not items:
            errors.append(f"{path}.all_of: must be a non-empty list")
            return
        for i, item in enumerate(items):
            _walk_condition(
                item,
                errors,
                path=f"{path}.all_of[{i}]",
                extra_obs=extra_obs,
                ontology_predicates=ontology_predicates,
            )
        return
    if "any_of" in node:
        items = node["any_of"]
        if not isinstance(items, list) or not items:
            errors.append(f"{path}.any_of: must be a non-empty list")
            return
        for i, item in enumerate(items):
            _walk_condition(
                item,
                errors,
                path=f"{path}.any_of[{i}]",
                extra_obs=extra_obs,
                ontology_predicates=ontology_predicates,
            )
        return
    if "not" in node:
        _walk_condition(
            node["not"],
            errors,
            path=f"{path}.not",
            extra_obs=extra_obs,
            ontology_predicates=ontology_predicates,
        )
        return
    if "fact" in node:
        name = node["fact"]
        if not isinstance(name, str) or not is_known_fact(name, extra_obs, ontology_predicates):
            errors.append(f"{path}: unknown fact {name!r}")
        ops = [op for op in COMPARATORS if op in node]
        if len(ops) != 1:
            errors.append(f"{path}: leaf must have exactly one of {', '.join(COMPARATORS)}")
        elif ops[0] == "in" and not isinstance(node["in"], list):
            errors.append(f"{path}.in: must be a list")
        return
    if "fact_attr" in node:
        attr = node["fact_attr"]
        if not isinstance(attr, str) or not attr.strip():
            errors.append(f"{path}.fact_attr: must be a non-empty string")
        status = node.get("status")
        if status is not None and status not in FACT_STATUSES:
            errors.append(f"{path}.status: unknown fact status {status!r}")
        ops = [op for op in COMPARATORS if op in node]
        if len(ops) != 1:
            errors.append(f"{path}: fact_attr leaf must have one of {', '.join(COMPARATORS)}")
        return
    errors.append(f"{path}: unknown condition shape (use all_of, any_of, not, fact, or fact_attr)")


def _extract_leaves(node: Any) -> list[dict[str, Any]]:
    if not isinstance(node, dict) or not node:
        return []
    if "all_of" in node:
        out: list[dict[str, Any]] = []
        for item in node["all_of"]:
            out.extend(_extract_leaves(item))
        return out
    if "any_of" in node:
        out = []
        for item in node["any_of"]:
            out.extend(_extract_leaves(item))
        return out
    if "not" in node:
        return []
    return [node]


def _conflicts_hard_rule(rule: RuleIn) -> list[str]:
    errors: list[str] = []
    then = rule.then or {}
    tool = then.get("tool")
    args = then.get("args") or {}
    leaves = _extract_leaves(rule.when)

    # Hard rule 3: never send a credential when guest.verified is explicitly false, or on voice.
    if rule.kind == "do" and tool == "send_credential":
        if args.get("channel") == "voice":
            errors.append("hard rule 3: rule cannot send a credential over voice")
        for leaf in leaves:
            if leaf.get("fact") == "guest.verified" and leaf.get("is") is False:
                errors.append(
                    "hard rule 3: rule cannot send_credential when guest.verified is false"
                )
            if leaf.get("fact") == "backup_key.code_status" and leaf.get("is") == "conflicting":
                errors.append(
                    "hard rule 7: rule cannot send_credential when backup_key.code_status is conflicting"
                )

    # Hard rule 9: no vendor/team job touching building heating/hot water/lift/wiring.
    if rule.kind == "do" and tool in ("open_tickets", "assign_vendor"):
        blob = json.dumps(args).lower()
        if any(w in blob for w in BUILDING_HEATING_WORDS):
            errors.append(
                "hard rule 9: rule cannot dispatch a vendor or colleague to building systems"
            )

    # Ranking bands cannot be changed by rules (section 7 & 15).
    if rule.kind == "rank":
        if "band" in then or "rank_band" in then:
            errors.append("ranking bands are fixed in code and cannot be changed by a rank rule")
        if "weight" not in then or not isinstance(then["weight"], int | float):
            errors.append("rank rule must specify numeric then.weight")

    # Playbook rules cannot change permissions or hard rules.
    if "permission" in then or "override_hard_rule" in then:
        errors.append("a rule cannot change permissions or override hard rules")

    return errors


def canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str)


def validate_rule(
    rule: RuleIn | dict[str, Any],
    *,
    playbook_steps: list[str] | None = None,
    active_rules: list[dict[str, Any]] | None = None,
    extra_observations: dict[str, list[Any]] | None = None,
    ontology_predicates: dict[str, Any] | set[str] | None = None,
) -> tuple[RuleIn | None, list[str]]:
    """Return ``(parsed_rule, errors)`` checking every constraint in section 15."""
    errors: list[str] = []
    try:
        parsed = rule if isinstance(rule, RuleIn) else RuleIn.model_validate(rule)
    except ValueError as exc:
        return None, [str(exc)]

    if parsed.kind == "rank":
        if parsed.playbook_id is not None:
            errors.append("rank rules must have playbook_id=null")
        if parsed.step is not None:
            errors.append("rank rules must have step=null")
    else:
        if not parsed.playbook_id:
            errors.append(f"{parsed.kind} rule requires playbook_id")
        if not parsed.step:
            errors.append(f"{parsed.kind} rule requires step")
        elif playbook_steps is not None and parsed.step not in playbook_steps:
            errors.append(
                f"unknown step {parsed.step!r} for playbook {parsed.playbook_id!r}; "
                f"known steps: {', '.join(playbook_steps)}"
            )

    _walk_condition(
        parsed.when,
        errors,
        extra_obs=extra_observations,
        ontology_predicates=ontology_predicates,
    )

    then = parsed.then or {}
    if parsed.kind == "gather":
        tool = then.get("tool")
        if not tool or tool not in READ_TOOLS:
            errors.append(f"gather rule requires a read tool in then.tool (got {tool!r})")
    elif parsed.kind == "do":
        tool = then.get("tool")
        if not tool or tool not in ALL_TOOLS:
            errors.append(f"do rule requires a known tool in then.tool (got {tool!r})")
    elif parsed.kind == "never":
        if not then.get("tool") and not then.get("must_not_say") and not then.get("forbid"):
            errors.append("never rule requires then.tool, then.must_not_say, or then.forbid")
        if then.get("tool") and then["tool"] not in ALL_TOOLS:
            errors.append(f"never rule references unknown tool {then['tool']!r}")
    elif parsed.kind == "require":
        if not then.get("waiting_for"):
            errors.append("require rule requires then.waiting_for")
        if then.get("action") and then["action"] not in (
            "start_verification",
            "ask_consent",
            "open_fact_check",
        ):
            if then["action"] not in ALL_TOOLS:
                errors.append(f"require rule references unknown action {then['action']!r}")
    elif parsed.kind == "say":
        if not then.get("must_say") and not then.get("must_not_say") and not then.get("point"):
            errors.append("say rule requires then.must_say, then.must_not_say, or then.point")
    elif parsed.kind == "wait":
        if "minutes" not in then and "until" not in then:
            errors.append("wait rule requires then.minutes or then.until")
    elif parsed.kind == "escalate":
        if not then.get("team") and not then.get("reason"):
            errors.append("escalate rule requires then.team or then.reason")
    elif parsed.kind == "done":
        next_step = then.get("next_step")
        if (
            next_step
            and next_step != "close"
            and playbook_steps is not None
            and next_step not in playbook_steps
        ):
            errors.append(f"done rule references unknown next_step {next_step!r}")

    errors.extend(_conflicts_hard_rule(parsed))

    # Check conflict with active rules in the same playbook + step: same condition & kind, different outcome.
    if active_rules and parsed.kind != "rank":
        my_when = canonical_json(parsed.when)
        my_then = canonical_json(parsed.then)
        for existing in active_rules:
            if (
                existing.get("status") == "active"
                and existing.get("playbook_id") == parsed.playbook_id
                and existing.get("step") == parsed.step
                and existing.get("kind") == parsed.kind
                and canonical_json(existing.get("when") or {}) == my_when
                and canonical_json(existing.get("then") or {}) != my_then
            ):
                errors.append(
                    f"conflicts with active rule {existing.get('id')}: same condition with a different outcome"
                )
            # Also check direct never vs do conflict on identical condition & tool.
            if (
                existing.get("status") == "active"
                and existing.get("playbook_id") == parsed.playbook_id
                and existing.get("step") == parsed.step
                and canonical_json(existing.get("when") or {}) == my_when
            ):
                if (
                    parsed.kind == "do"
                    and existing.get("kind") == "never"
                    and existing.get("then", {}).get("tool") == then.get("tool")
                    and then.get("tool") is not None
                ):
                    errors.append(
                        f"conflicts with active never rule {existing.get('id')} forbidding {then.get('tool')}"
                    )

    return (parsed if not errors else None), errors
