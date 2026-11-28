"""Deterministic rule evaluator (plan section 15).

Evaluation order within a step is fixed:
  1. ``never``    — forbids tools or phrases in this step
  2. ``require``  — holds ``do`` rules until condition is met, records what is waited for
  3. ``gather``   — runs a read tool to fill an unknown fact
  4. ``escalate`` — hands the need to a person or team
  5. ``do``       — highest priority matching rule (ties broken by lowest id)
  6. ``say``      — lines added to the turn's staged reply brief
  7. ``wait``     — schedules a wake and ends the turn
  8. ``done``     — closes the step and moves to the next or named step

A condition on an ``unknown`` fact is NOT met (unless explicitly testing ``is: "unknown"``).
"""

from dataclasses import dataclass, field
from typing import Any

from app.rules.snapshot import FactSnapshot


def _compare(actual: Any, node: dict[str, Any]) -> bool:
    if "is" in node:
        expected = node["is"]
        if expected == "unknown":
            return actual is None or actual == "unknown"
        if actual is None or actual == "unknown":
            return False
        return actual == expected
    if actual is None or actual == "unknown":
        return False
    if "in" in node:
        return actual in node["in"]
    try:
        num_actual = float(actual)
    except (TypeError, ValueError):
        return False
    if "lt" in node:
        return num_actual < float(node["lt"])
    if "gt" in node:
        return num_actual > float(node["gt"])
    if "lte" in node:
        return num_actual <= float(node["lte"])
    if "gte" in node:
        return num_actual >= float(node["gte"])
    return False


def matches(when: dict[str, Any] | None, snap: FactSnapshot) -> bool:
    """Evaluate a condition tree against ``snap``. Unknown facts never satisfy a condition."""
    if not when:
        return True
    if "all_of" in when:
        return all(matches(child, snap) for child in when["all_of"])
    if "any_of" in when:
        return any(matches(child, snap) for child in when["any_of"])
    if "not" in when:
        inner = when["not"]
        # If the inner leaf references an unknown fact (and isn't testing is:"unknown"),
        # a condition on an unknown fact is not met.
        if (
            isinstance(inner, dict)
            and "fact" in inner
            and inner.get("is") != "unknown"
            and snap.get(inner["fact"]) in (None, "unknown")
        ):
            return False
        return not matches(inner, snap)
    if "fact" in when:
        actual = snap.get(when["fact"])
        return _compare(actual, when)
    if "fact_attr" in when:
        entry = snap.get_db_fact(when["fact_attr"])
        if entry is None:
            return when.get("is") == "unknown" or when.get("status") == "unknown"
        want_status = when.get("status")
        if want_status is not None and entry.get("status") != want_status:
            return False
        return _compare(entry.get("value"), when)
    return False


@dataclass
class RuleAction:
    kind: str  # gather | require | escalate | do | wait | done
    rule_id: int
    tool: str | None = None
    args: dict[str, Any] = field(default_factory=dict)
    then: dict[str, Any] = field(default_factory=dict)
    why: str = ""


@dataclass
class EvalResult:
    action: RuleAction | None = None
    forbidden_tools: set[str] = field(default_factory=set)
    must_say: list[dict[str, Any]] = field(default_factory=list)
    must_not_say: list[str] = field(default_factory=list)
    waiting_for: str | None = None
    fired_rule_ids: list[int] = field(default_factory=list)
    matched_any: bool = False


def _ordered(rules: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Highest priority first, ties broken by lowest id."""
    return sorted(rules, key=lambda r: (-int(r.get("priority", 50)), int(r.get("id", 0))))


def filter_applicable(
    rules: list[dict[str, Any]],
    *,
    ruleset_seq: int | None = None,
    step: str | None = None,
    status: str = "active",
) -> list[dict[str, Any]]:
    """Active rules for a step.

    A running need pins ``ruleset_seq``, so newly activated rules do not change it mid-flight.
    Retirement is immediate: retired rules have ``status == 'retired'`` and never pass this filter.
    """
    out = []
    for r in rules:
        if r.get("status") != status:
            continue
        if step is not None and r.get("step") != step:
            continue
        if status == "active" and ruleset_seq is not None and ruleset_seq > 0:
            active_from = r.get("active_from_seq")
            if active_from is not None and active_from > ruleset_seq:
                continue
        out.append(r)
    return out


def advance_while_done(
    step_ids: list[str],
    current_step: str,
    all_step_rules: list[dict[str, Any]],
    snap: FactSnapshot,
    *,
    ruleset_seq: int | None = None,
) -> tuple[str, bool, list[int]]:
    """Apply ``done`` rules in code until the current step is not done (or item closes).

    Returns ``(new_step_id, closed, fired_done_rule_ids)``.
    """
    if not step_ids:
        return current_step, False, []
    cur = current_step if current_step in step_ids else step_ids[0]
    fired: list[int] = []
    visited: set[str] = set()
    while cur not in visited:
        visited.add(cur)
        done_rules = [
            r
            for r in _ordered(filter_applicable(all_step_rules, ruleset_seq=ruleset_seq, step=cur))
            if r.get("kind") == "done"
        ]
        matched = next((r for r in done_rules if matches(r.get("when"), snap)), None)
        if matched is None:
            return cur, False, fired
        fired.append(int(matched["id"]))
        nxt = (matched.get("then") or {}).get("next_step")
        if nxt == "close":
            return cur, True, fired
        if nxt and nxt in step_ids:
            cur = nxt
            continue
        idx = step_ids.index(cur)
        if idx + 1 < len(step_ids):
            cur = step_ids[idx + 1]
        else:
            return cur, True, fired
    return cur, False, fired


def evaluate_step(
    rules: list[dict[str, Any]],
    snap: FactSnapshot,
    *,
    skip: set[int] | None = None,
) -> EvalResult:
    """Evaluate active rules for one step in the fixed order of section 15."""
    skip_ids = skip or set()
    ordered = _ordered(rules)
    res = EvalResult()

    # 1. never
    for r in ordered:
        if r.get("kind") == "never" and matches(r.get("when"), snap):
            res.matched_any = True
            res.fired_rule_ids.append(int(r["id"]))
            then = r.get("then") or {}
            if then.get("tool"):
                res.forbidden_tools.add(then["tool"])
            if then.get("must_not_say"):
                res.must_not_say.append(str(then["must_not_say"]))

    # Collect say rules early so they always attach to the turn's staged reply brief.
    for r in ordered:
        if r.get("kind") == "say" and matches(r.get("when"), snap):
            res.matched_any = True
            res.fired_rule_ids.append(int(r["id"]))
            then = r.get("then") or {}
            if then.get("must_not_say"):
                res.must_not_say.append(str(then["must_not_say"]))
            if then.get("must_say") or then.get("point"):
                res.must_say.append({"rule_id": int(r["id"]), **then})

    # 2. require (holds do rules if its blocking condition matches)
    for r in ordered:
        if (
            r.get("kind") == "require"
            and int(r["id"]) not in skip_ids
            and matches(r.get("when"), snap)
        ):
            res.matched_any = True
            res.fired_rule_ids.append(int(r["id"]))
            then = r.get("then") or {}
            res.waiting_for = str(then.get("waiting_for") or "requirement")
            res.action = RuleAction(
                kind="require",
                rule_id=int(r["id"]),
                tool=then.get("action"),
                args=dict(then.get("args") or {}),
                then=then,
                why=r.get("why") or "",
            )
            return res

    # 3. gather (run a read tool to fill an unknown fact)
    for r in ordered:
        if (
            r.get("kind") == "gather"
            and int(r["id"]) not in skip_ids
            and matches(r.get("when"), snap)
        ):
            then = r.get("then") or {}
            tool = then.get("tool")
            if tool and tool in res.forbidden_tools:
                continue
            res.matched_any = True
            res.fired_rule_ids.append(int(r["id"]))
            res.action = RuleAction(
                kind="gather",
                rule_id=int(r["id"]),
                tool=tool,
                args=dict(then.get("args") or {}),
                then=then,
                why=r.get("why") or "",
            )
            return res

    # 4. escalate
    for r in ordered:
        if (
            r.get("kind") == "escalate"
            and int(r["id"]) not in skip_ids
            and matches(r.get("when"), snap)
        ):
            then = r.get("then") or {}
            res.matched_any = True
            res.fired_rule_ids.append(int(r["id"]))
            res.action = RuleAction(
                kind="escalate",
                rule_id=int(r["id"]),
                then=then,
                why=r.get("why") or "",
            )
            return res

    # 5. do (highest priority matching rule not forbidden or skipped)
    for r in ordered:
        if r.get("kind") == "do" and int(r["id"]) not in skip_ids and matches(r.get("when"), snap):
            then = r.get("then") or {}
            tool = then.get("tool")
            if tool and tool in res.forbidden_tools:
                continue
            res.matched_any = True
            res.fired_rule_ids.append(int(r["id"]))
            res.action = RuleAction(
                kind="do",
                rule_id=int(r["id"]),
                tool=tool,
                args=dict(then.get("args") or {}),
                then=then,
                why=r.get("why") or "",
            )
            return res

    # 6. wait (schedule a wake and end the turn)
    for r in ordered:
        if (
            r.get("kind") == "wait"
            and int(r["id"]) not in skip_ids
            and matches(r.get("when"), snap)
        ):
            then = r.get("then") or {}
            res.matched_any = True
            res.fired_rule_ids.append(int(r["id"]))
            res.action = RuleAction(
                kind="wait",
                rule_id=int(r["id"]),
                then=then,
                why=r.get("why") or "",
            )
            return res

    return res


def has_matching_action_rule(
    rules: list[dict[str, Any]], snap: FactSnapshot, *, skip: set[int] | None = None
) -> bool:
    """True when at least one executable rule (require/gather/escalate/do/wait) matches."""
    res = evaluate_step(rules, snap, skip=skip)
    return res.action is not None
