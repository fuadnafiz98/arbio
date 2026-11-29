"""Playbook rule storage, ruleset sequence management, seeding, and shadow auto-activation (section 15)."""

import json
from pathlib import Path
from typing import Any

from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.sql import ColumnElement

from app.db.models import decisions, ontology_predicates, playbook_rules, ruleset_meta
from app.db.session import Row, Tx
from app.events.stream import Audience
from app.rules.backtest import backtest_rule
from app.rules.evaluator import matches
from app.rules.schema import RuleIn, validate_rule
from app.rules.snapshot import FactSnapshot

SEED_RULES_PATH = Path(__file__).resolve().parents[1] / "playbooks" / "seed" / "rules.seed.json"
ALLOWED_MOVES = {
    ("draft", "shadow"),
    ("shadow", "active"),
    ("draft", "retired"),
    ("shadow", "retired"),
    ("active", "retired"),
}
AUTO_ACTIVATE_KINDS = {"gather", "say"}
AUTO_ACTIVATE_AGREEMENTS = 10
MIN_CASES_FOR_SHADOW = 3
RETIRE_OVERRIDE_SHARE = 0.35
RETIRE_MIN_FIRINGS = 3


class RuleError(ValueError):
    def __init__(self, errors: list[str], status: int = 422):
        super().__init__("; ".join(errors))
        self.errors = errors
        self.status = status


async def current_seq(tx: Tx) -> int:
    row = await tx.first(tx.select(ruleset_meta))
    return int(row["seq"]) if row else 0


async def bump_seq(tx: Tx) -> int:
    row = await tx.first(tx.select(ruleset_meta).with_for_update())
    if row is None:
        inserted = await tx.one(
            insert(ruleset_meta)
            .values(organisation_id=tx.org, seq=1)
            .on_conflict_do_update(
                index_elements=["organisation_id"], set_={"seq": ruleset_meta.c.seq + 1}
            )
            .returning(ruleset_meta)
        )
        return int(inserted["seq"])
    updated = await tx.set(ruleset_meta, tx.org, seq=int(row["seq"]) + 1)
    assert updated is not None
    return int(updated["seq"])


async def list_rules(
    tx: Tx,
    *,
    playbook_id: str | None = None,
    step: str | None = None,
    kind: str | None = None,
    status: str | None = None,
    created_by: str | None = None,
) -> list[Row]:
    where = []
    if playbook_id is not None:
        where.append(playbook_rules.c.playbook_id == playbook_id)
    if step is not None:
        where.append(playbook_rules.c.step == step)
    if kind is not None:
        where.append(playbook_rules.c.kind == kind)
    if status is not None:
        where.append(playbook_rules.c.status == status)
    if created_by is not None:
        where.append(playbook_rules.c.created_by == created_by)
    return await tx.all(
        tx.select(playbook_rules, *where).order_by(
            playbook_rules.c.priority.desc(), playbook_rules.c.id
        )
    )


def _certified_or_unpaired(tx: Tx) -> ColumnElement[bool]:
    certified = tx.select_cols(ontology_predicates, ontology_predicates.c.id).where(
        ontology_predicates.c.status == "certified"
    )
    linked = playbook_rules.c.ontology_predicate_id
    return linked.is_(None) | linked.in_(certified)


async def active_rules_for(
    tx: Tx,
    playbook_id: str,
    *,
    ruleset_seq: int | None = None,
    step: str | None = None,
) -> list[dict[str, Any]]:
    """Active rules for a playbook, respecting pinned ``ruleset_seq`` and immediate retirement."""
    where = [
        playbook_rules.c.playbook_id == playbook_id,
        playbook_rules.c.status == "active",
        _certified_or_unpaired(tx),
    ]
    if step is not None:
        where.append(playbook_rules.c.step == step)
    rows = await tx.all(
        tx.select(playbook_rules, *where).order_by(
            playbook_rules.c.priority.desc(), playbook_rules.c.id
        )
    )
    out = []
    for r in rows:
        if ruleset_seq and ruleset_seq > 0 and r["active_from_seq"] is not None:
            if int(r["active_from_seq"]) > ruleset_seq:
                continue
        out.append(dict(r))
    return out


async def shadow_rules_for(tx: Tx, playbook_id: str, step: str) -> list[dict[str, Any]]:
    rows = await tx.all(
        tx.select(
            playbook_rules,
            playbook_rules.c.playbook_id == playbook_id,
            playbook_rules.c.step == step,
            playbook_rules.c.status == "shadow",
            _certified_or_unpaired(tx),
        ).order_by(playbook_rules.c.priority.desc(), playbook_rules.c.id)
    )
    return [dict(r) for r in rows]


async def active_rank_rules(tx: Tx) -> list[dict[str, Any]]:
    rows = await tx.all(
        tx.select(
            playbook_rules,
            playbook_rules.c.kind == "rank",
            playbook_rules.c.status == "active",
            _certified_or_unpaired(tx),
        ).order_by(playbook_rules.c.priority.desc(), playbook_rules.c.id)
    )
    return [dict(r) for r in rows]


async def _playbook_step_ids(
    tx: Tx, playbook_id: str | None
) -> tuple[list[str] | None, dict[str, list[Any]] | None]:
    if not playbook_id:
        return None, None
    from app.playbooks import store as pb_store

    got = await pb_store.active(tx, playbook_id)
    if got is None:
        return [], None
    _, body = got
    return [s.step_id(i) for i, s in enumerate(body.steps)], body.observations


async def _ontology_predicate_slugs(tx: Tx, *, include_draft: bool = False) -> set[str]:
    statuses = ("certified", "draft") if include_draft else ("certified",)
    rows = await tx.all(tx.select(ontology_predicates, ontology_predicates.c.status.in_(statuses)))
    return {str(r["slug"]) for r in rows}


async def create_rule(
    tx: Tx,
    services: Any,
    data: RuleIn | dict[str, Any],
    *,
    created_by: str = "staff",
    status: str = "draft",
    approved_by: str | None = None,
    run_backtest: bool = True,
) -> Row:
    raw = data.model_dump() if isinstance(data, RuleIn) else dict(data)
    pb_id = raw.get("playbook_id")
    step_ids, extra_obs = await _playbook_step_ids(tx, pb_id)
    if pb_id and step_ids == []:
        raise RuleError([f"unknown playbook {pb_id!r}"])
    existing_active = (
        [dict(r) for r in await list_rules(tx, playbook_id=pb_id, status="active")] if pb_id else []
    )
    ont_slugs = await _ontology_predicate_slugs(tx, include_draft=(status == "draft"))
    parsed, errors = validate_rule(
        raw,
        playbook_steps=step_ids,
        active_rules=existing_active,
        extra_observations=extra_obs,
        ontology_predicates=ont_slugs,
    )
    if parsed is None:
        raise RuleError(errors)

    bt = await backtest_rule(tx, parsed.model_dump()) if run_backtest else None
    seq = await bump_seq(tx) if status == "active" else None
    row = await tx.insert(
        playbook_rules,
        {
            "playbook_id": parsed.playbook_id,
            "step": parsed.step,
            "kind": parsed.kind,
            "priority": parsed.priority,
            "when": parsed.when,
            "then": parsed.then,
            "why": parsed.why,
            "status": status,
            "created_by": created_by,
            "evidence": parsed.evidence,
            "backtest": bt,
            "approved_by": approved_by,
            "active_from_seq": seq,
            "ontology_predicate_id": parsed.ontology_predicate_id,
            "created_at": services.now() if services else func.now(),
        },
    )
    if services and status == "draft":
        tx.after_commit(
            lambda: services.bus.publish(
                "rule.proposed",
                row["id"],
                f"rule proposed ({parsed.kind}): {parsed.why[:80]}",
                services.now(),
                Audience(),
            )
        )
    return row


async def _evidence_case_count(tx: Tx, evidence_ids: list[int]) -> int:
    if not evidence_ids:
        return 0
    rows = await tx.all(tx.select(decisions, decisions.c.id.in_(evidence_ids)))
    return len({r["case_id"] for r in rows if r["case_id"] is not None})


async def set_status(
    tx: Tx,
    services: Any,
    rule_id: int,
    new_status: str,
    *,
    by: str,
    endorsed_by_admin: bool = False,
) -> Row:
    row = await tx.get(playbook_rules, rule_id)
    if row is None:
        raise LookupError("rule")
    cur = row["status"]
    if (cur, new_status) not in ALLOWED_MOVES:
        raise RuleError([f"cannot move rule {cur} -> {new_status}"], status=409)

    pred_id = row["ontology_predicate_id"]
    if new_status in ("shadow", "active") and pred_id is not None:
        pred = await tx.first(
            tx.select(ontology_predicates, ontology_predicates.c.id == pred_id).with_for_update()
        )
        if pred is None or pred["status"] != "certified":
            pred_label = pred["slug"] if pred else f"id={pred_id}"
            raise RuleError(
                [
                    f"rule cannot move {cur} -> {new_status} until ontology predicate "
                    f"{pred_label!r} is certified"
                ],
                status=409,
            )

    if new_status == "shadow" and not endorsed_by_admin:
        cases_n = await _evidence_case_count(tx, list(row["evidence"] or []))
        if cases_n < MIN_CASES_FOR_SHADOW:
            raise RuleError(
                [
                    f"rule needs at least {MIN_CASES_FOR_SHADOW} separate cases behind it "
                    f"(has {cases_n}) or an admin's endorsement before leaving draft"
                ],
                status=409,
            )

    if new_status == "active":
        # Re-check against currently active rules before activating.
        step_ids, extra_obs = await _playbook_step_ids(tx, row["playbook_id"])
        existing_active = (
            [
                dict(r)
                for r in await list_rules(tx, playbook_id=row["playbook_id"], status="active")
                if r["id"] != rule_id
            ]
            if row["playbook_id"]
            else []
        )
        ont_slugs = await _ontology_predicate_slugs(tx, include_draft=False)
        _, errors = validate_rule(
            {
                "playbook_id": row["playbook_id"],
                "step": row["step"],
                "kind": row["kind"],
                "priority": row["priority"],
                "when": row["when"],
                "then": row["then"],
                "why": row["why"],
                "ontology_predicate_id": row["ontology_predicate_id"],
            },
            playbook_steps=step_ids,
            active_rules=existing_active,
            extra_observations=extra_obs,
            ontology_predicates=ont_slugs,
        )
        if errors:
            raise RuleError(errors, status=409)

    values: dict[str, Any] = {"status": new_status}
    if new_status == "active":
        seq = await bump_seq(tx)
        values["active_from_seq"] = seq
        values["approved_by"] = by
    elif new_status == "retired":
        seq = await bump_seq(tx)
        values["retired_at_seq"] = seq
    updated = await tx.set(playbook_rules, rule_id, **values)
    assert updated is not None
    if services and new_status == "active":
        tx.after_commit(
            lambda: services.bus.publish(
                "rule.activated",
                rule_id,
                f"rule {rule_id} activated ({updated['kind']})",
                services.now(),
                Audience(),
            )
        )
    return updated


async def record_fired(tx: Tx, rule_ids: list[int]) -> None:
    for rid in set(rule_ids):
        await tx.execute(
            tx.update(playbook_rules, playbook_rules.c.id == rid).values(
                fired=playbook_rules.c.fired + 1
            )
        )


async def record_met(tx: Tx, rule_ids: list[int]) -> None:
    for rid in set(rule_ids):
        await tx.execute(
            tx.update(playbook_rules, playbook_rules.c.id == rid).values(
                met_after=playbook_rules.c.met_after + 1
            )
        )


async def record_override(tx: Tx, rule_ids: list[int]) -> list[int]:
    """Increment override count; returns rule ids that crossed the retirement proposal threshold."""
    to_retire: list[int] = []
    for rid in set(rule_ids):
        row = await tx.get(playbook_rules, rid)
        if not row:
            continue
        over = int(row["overridden"] or 0) + 1
        fired = max(1, int(row["fired"] or 0))
        await tx.set(playbook_rules, rid, overridden=over)
        if fired >= RETIRE_MIN_FIRINGS and (over / fired) > RETIRE_OVERRIDE_SHARE:
            to_retire.append(rid)
    return to_retire


async def evaluate_shadow_rules(
    tx: Tx,
    services: Any,
    playbook_id: str,
    step: str,
    snap: FactSnapshot,
    *,
    actual_tool: str | None,
    actual_reply: str | None = None,
) -> list[dict[str, Any]]:
    """Run shadow rules without acting; count agreement and auto-activate gather/say rules."""
    shadows = await shadow_rules_for(tx, playbook_id, step)
    out: list[dict[str, Any]] = []
    for r in shadows:
        if not matches(r.get("when"), snap):
            continue
        then = r.get("then") or {}
        want_tool = then.get("tool")
        if r["kind"] == "say":
            if not actual_reply:
                continue
            low = actual_reply.lower()
            must = (then.get("must_say") or "").strip().lower()
            must_not = (then.get("must_not_say") or "").strip().lower()
            agreed = (not must or must in low) and (not must_not or must_not not in low)
        elif want_tool is not None:
            agreed = actual_tool == want_tool
        else:
            continue
        if agreed:
            agree = int(r["shadow_agree"] or 0) + 1
            disagree = int(r["shadow_disagree"] or 0)
            await tx.set(playbook_rules, r["id"], shadow_agree=agree)
            # gather and say rules activate by themselves after 10 shadow agreements and 0 disagreements.
            if (
                r["kind"] in AUTO_ACTIVATE_KINDS
                and agree >= AUTO_ACTIVATE_AGREEMENTS
                and disagree == 0
            ):
                try:
                    await set_status(tx, services, r["id"], "active", by="auto_shadow")
                except RuleError:
                    pass
            out.append({"rule_id": r["id"], "agreed": True, "shadow_agree": agree})
        else:
            disagree = int(r["shadow_disagree"] or 0) + 1
            await tx.set(playbook_rules, r["id"], shadow_disagree=disagree)
            out.append({"rule_id": r["id"], "agreed": False, "shadow_disagree": disagree})
    return out


async def seed_rules(tx: Tx, services: Any = None) -> int:
    """Seed initial rules for cannot_get_in, lock_battery_low, building_outage, compensation, and rank."""
    if not SEED_RULES_PATH.exists():
        return 0
    items = json.loads(SEED_RULES_PATH.read_text())
    seq = await bump_seq(tx)
    n = 0
    for item in items:
        step_ids, extra_obs = await _playbook_step_ids(tx, item.get("playbook_id"))
        parsed, errors = validate_rule(
            item, playbook_steps=step_ids, active_rules=[], extra_observations=extra_obs
        )
        if parsed is None:
            raise RuleError([f"seed rule {item.get('why', '?')}: {e}" for e in errors])
        await tx.insert(
            playbook_rules,
            {
                "playbook_id": parsed.playbook_id,
                "step": parsed.step,
                "kind": parsed.kind,
                "priority": parsed.priority,
                "when": parsed.when,
                "then": parsed.then,
                "why": parsed.why,
                "status": "active",
                "created_by": "seed",
                "evidence": [],
                "approved_by": "seed",
                "active_from_seq": seq,
                "created_at": services.now() if services else func.now(),
            },
        )
        n += 1
    return n
