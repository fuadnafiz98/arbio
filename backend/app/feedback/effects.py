"""The four effects of a correction, fastest first (plan section 23).

1. The case: the correction enters as a ``feedback`` event and the session takes a turn.
2. The playbook: a precedent is stored and a correction counted on the version the need
   runs; repeated corrections propose a new draft version.
3. The permission: for a ``notify`` decision corrected on timing or step, the engine
   proposes through the permission port that the tool drop one level. It never changes
   policy itself.
4. The model tier: a situation type corrected again and again is recorded as one tier up.

Feedback never edits the hard rules or raises a permission.
"""

from typing import Any

import sqlalchemy as sa

from app.db.models import cases, decisions, feedback, needs, playbook_versions, precedents
from app.db.session import Row, Tx
from app.events.envelope import internal
from app.events.queue import enqueue
from app.playbooks import store as playbook_store

CORRECTIONS_FOR_DRAFT = 2
# A wrong statement to a guest (S12-style) is worth a draft after one correction.
FAST_REASONS = {"wrong_message": 1}
TIER_UP_AFTER = 3
DEMOTE_REASONS = ("wrong_timing", "wrong_step")
NEXT_LEVEL = {"allow": "notify", "notify": "ask"}


async def situation_of(tx: Tx, decision: Row) -> tuple[str | None, Row | None]:
    need = await tx.get(needs, decision["need_id"]) if decision["need_id"] else None
    return decision["situation_type"] or (need["situation_type"] if need else None), need


async def case_effect(tx: Tx, services: Any, fb: Row, decision: Row) -> dict[str, Any] | None:
    if not decision["case_id"] and not decision["fault_id"]:
        return None
    refs = {
        "case_id": decision["case_id"],
        "decision_id": decision["id"],
        "reason": fb["reason"],
        "note": fb["note"],
        "source": "admin",
    }
    if decision["fault_id"]:
        refs["fault_id"] = decision["fault_id"]
    event_id, _ = await enqueue(
        tx,
        services,
        internal(
            "feedback",
            services.now(),
            refs,
            fb["note"] or f"Correction: {fb['reason']}",
            dedupe=f"feedback:{fb['id']}",
        ),
    )
    return {"kind": "case_event", "case_id": decision["case_id"], "event_id": event_id}


async def _corrections_on_version(tx: Tx, version_id: int) -> list[Row]:
    stmt = (
        sa.select(feedback.c.id, feedback.c.reason, feedback.c.note, feedback.c.decision_id)
        .join(decisions, decisions.c.id == feedback.c.decision_id)
        .join(needs, needs.c.id == decisions.c.need_id)
        .where(
            feedback.c.organisation_id == tx.org,
            feedback.c.from_type == "admin",
            needs.c.playbook_version_id == version_id,
        )
        .order_by(feedback.c.id)
    )
    return await tx.all(stmt)


async def playbook_effects(
    tx: Tx,
    services: Any,
    fb: Row,
    decision: Row,
    need: Row | None,
    situation_type: str | None,
    team: str | None,
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    case = await tx.get(cases, decision["case_id"]) if decision["case_id"] else None
    what = f"Correction on decision {decision['id']} ({decision['tool'] or decision['decided']})"
    prec = await tx.insert(
        precedents,
        {
            "need_id": decision["need_id"],
            "situation_type": situation_type or "unknown",
            "unit_id": case["unit_id"] if case else None,
            "what_was_done": f"{what}: {fb['reason']}" + (f". {fb['note']}" if fb["note"] else ""),
            "outcome": "corrected",
            "decided_by_team": team,
            "source_ref": f"feedback:{fb['id']}",
            "at": services.now(),
        },
    )
    out.append({"kind": "precedent", "precedent_id": prec["id"]})
    version_id = need["playbook_version_id"] if need else None
    if not version_id:
        return out
    await playbook_store.count(tx, version_id, "corrections")
    version = await tx.get(playbook_versions, version_id)
    assert version is not None
    out.append(
        {
            "kind": "playbook_correction",
            "version_id": version_id,
            "corrections": version["corrections"],
        }
    )
    needed = FAST_REASONS.get(fb["reason"], CORRECTIONS_FOR_DRAFT)
    if version["corrections"] < needed:
        return out
    pending = await tx.first(
        tx.select(
            playbook_versions,
            playbook_versions.c.based_on == version_id,
            playbook_versions.c.status == "draft",
        )
    )
    if pending:
        out.append({"kind": "playbook_draft_exists", "version_id": pending["id"]})
        return out
    corrections = await _corrections_on_version(tx, version_id)
    notes = [c["note"] for c in corrections if c["reason"] == fb["reason"] and c["note"]]
    evidence = sorted({c["decision_id"] for c in corrections if c["decision_id"]})
    try:
        draft = await playbook_store_propose(
            tx,
            services,
            playbook_id=version["playbook_id"],
            reason=fb["reason"],
            notes=notes or [fb["note"] or fb["reason"]],
            evidence_decision_ids=evidence,
        )
    except (LookupError, ValueError) as exc:
        out.append({"kind": "playbook_draft_failed", "error": str(exc)})
        return out
    out.append(
        {"kind": "playbook_draft", "version_id": draft["id"], "playbook_id": draft["playbook_id"]}
    )
    return out


async def playbook_store_propose(tx: Tx, services: Any, **kw: Any) -> Row:
    from app.playbooks.improve import propose_version

    return await propose_version(tx, services, **kw)


async def permission_effect(
    tx: Tx, services: Any, fb: Row, decision: Row, situation_type: str | None
) -> dict[str, Any] | None:
    if fb["reason"] not in DEMOTE_REASONS or decision["level"] != "notify" or not decision["tool"]:
        return None
    same = await tx.scalars(
        tx.select_cols(decisions, decisions.c.id)
        .join(feedback, feedback.c.decision_id == decisions.c.id)
        .where(
            decisions.c.tool == decision["tool"],
            decisions.c.level == "notify",
            feedback.c.reason.in_(DEMOTE_REASONS),
        )
    )
    body = {
        "action": f"tool:{decision['tool']}",
        "situation_type": situation_type,
        "change": "demote",
        "reason": f"{fb['reason']}: {fb['note'] or 'corrected by staff'}",
        "evidence": sorted(set(same) | {decision["id"]}),
    }
    effect = {
        "kind": "permission_proposal",
        "action": body["action"],
        "situation_type": situation_type,
        "change": "demote",
        "from_level": "notify",
        "to_level": NEXT_LEVEL["notify"],
    }
    try:
        await services.permission.propose_adjustment(body, f"feedback:{fb['id']}:demote")
    except Exception as exc:  # the permission service is out of scope; the row keeps the intent
        return {**effect, "status": "failed", "error": type(exc).__name__}
    return {**effect, "status": "proposed"}


async def tier_effect(tx: Tx, fb: Row, situation_type: str | None) -> dict[str, Any] | None:
    if not situation_type:
        return None
    stmt = (
        sa.select(sa.func.count())
        .select_from(feedback)
        .join(decisions, decisions.c.id == feedback.c.decision_id)
        .outerjoin(needs, needs.c.id == decisions.c.need_id)
        .where(
            feedback.c.organisation_id == tx.org,
            feedback.c.from_type == "admin",
            sa.func.coalesce(decisions.c.situation_type, needs.c.situation_type) == situation_type,
        )
    )
    corrections = int(await tx.scalar(stmt) or 0)
    if corrections < TIER_UP_AFTER:
        return None
    already = await tx.count(
        feedback,
        feedback.c.id != fb["id"],
        feedback.c.effects.contains([{"kind": "tier_up", "situation_type": situation_type}]),
    )
    if already:
        return None
    return {"kind": "tier_up", "situation_type": situation_type, "corrections": corrections}


async def rule_effects(
    tx: Tx,
    services: Any,
    fb: Row,
    decision: Row,
    need: Row | None,
    situation_type: str | None,
) -> list[dict[str, Any]]:
    """Feedback effects on playbook rules and rank rules (plan sections 15 & 23)."""
    from app.rules import learn
    from app.rules import store as rule_store

    out: list[dict[str, Any]] = []
    reason = fb["reason"]
    note = fb["note"] or reason

    if reason == "wrong_rule":
        fired_ids = list(decision["rule_ids"] or [])
        if fired_ids:
            to_retire = await rule_store.record_override(tx, fired_ids)
            out.append({"kind": "rule_override", "rule_ids": fired_ids})
            if to_retire:
                out.append({"kind": "rule_retirement_proposed", "rule_ids": to_retire})

    if reason == "wrong_rank":
        draft = await learn.propose_rule(
            tx,
            services,
            playbook_id=None,
            step=None,
            reason="wrong_rank",
            note=note,
            evidence_decision_ids=[int(decision["id"])],
            created_by="agent",
        )
        if draft is not None:
            out.append(
                {
                    "kind": "rank_rule_draft",
                    "rule_id": draft["id"],
                    "backtest": draft["backtest"],
                }
            )
        return out

    if situation_type and reason in (
        "wrong_rule",
        "wrong_message",
        "wrong_step",
        "wrong_team",
        "wrong_vendor",
    ):
        pb_id = need["playbook_id"] if need and need["playbook_id"] else None
        if not pb_id:
            from app.playbooks import store as pb_store

            found_pb = await pb_store.active(tx, situation_type)
            pb_id = found_pb[1].id if found_pb else situation_type
        step = need["step_id"] if need and "step_id" in need else None
        if (
            reason == "wrong_rule"
            and decision["rule_ids"]
            and decision["tool"]
            and decision["case_id"]
            and fb["note"]
            and need
            and need["case_id"] == decision["case_id"]
        ):
            from app.ontology.learn import propose_feedback_rule

            try:
                async with tx.conn.begin_nested():
                    paired = await propose_feedback_rule(
                        tx, services, fb=fb, decision=decision, playbook_id=pb_id
                    )
            except rule_store.RuleError:
                paired = None
            if paired is not None:
                predicate, rule = paired
                out.append(
                    {
                        "kind": "rule_draft",
                        "rule_id": rule["id"],
                        "playbook_id": rule["playbook_id"],
                        "backtest": rule["backtest"],
                        "ontology_predicate_id": predicate["id"],
                    }
                )
                return out
        draft = await learn.propose_rule(
            tx,
            services,
            playbook_id=pb_id,
            step=step,
            reason=reason,
            note=note,
            evidence_decision_ids=[int(decision["id"])],
            created_by="agent",
            tool=decision["tool"],
        )
        if draft is not None:
            out.append(
                {
                    "kind": "rule_draft",
                    "rule_id": draft["id"],
                    "playbook_id": draft["playbook_id"],
                    "backtest": draft["backtest"],
                }
            )
    return out


async def apply(
    tx: Tx, services: Any, fb: Row, decision: Row, *, team: str | None, notify_case: bool
) -> list[dict[str, Any]]:
    situation_type, need = await situation_of(tx, decision)
    out: list[dict[str, Any]] = []
    if notify_case and (case := await case_effect(tx, services, fb, decision)):
        out.append(case)
    out += await playbook_effects(tx, services, fb, decision, need, situation_type, team)
    out += await rule_effects(tx, services, fb, decision, need, situation_type)
    perm = await permission_effect(tx, services, fb, decision, situation_type)
    if perm:
        out.append(perm)
    tier = await tier_effect(tx, fb, situation_type)
    if tier:
        out.append(tier)
    return out
