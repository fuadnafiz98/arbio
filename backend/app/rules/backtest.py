"""Backtesting candidate rules against stored decision snapshots.

Design note: a candidate rule is run against stored decision snapshots first, so it is
compared with what was decided in past cases before it is activated. The result is only
as broad as the stored history, so a rule for a rare situation gets little evidence.
"""

from typing import Any

from app.db.models import decisions, needs, ontology_predicates
from app.db.session import Tx
from app.ontology.ground import resolve_snapshot_fact
from app.rules.evaluator import matches
from app.rules.snapshot import FactSnapshot


def backtest_snapshots(
    rule: dict[str, Any],
    past_decisions: list[dict[str, Any]],
) -> dict[str, Any]:
    """Pure backtest over a list of decision dicts (used by both DB backtest and unit tests)."""
    total = 0
    would_fire = 0
    agreed = 0
    disagreed = 0
    met_after = 0
    when = rule.get("when") or {}
    then = rule.get("then") or {}
    want_tool = then.get("tool")

    for d in past_decisions:
        raw_snap = d.get("snapshot")
        if not isinstance(raw_snap, dict):
            continue
        total += 1
        snap = FactSnapshot(
            facts=dict(raw_snap.get("facts") or {}),
            db_facts=dict(raw_snap.get("db_facts") or {}),
            meta=dict(raw_snap.get("meta") or {}),
        )
        if not matches(when, snap):
            continue
        would_fire += 1
        actual_tool = d.get("tool")
        if want_tool and actual_tool:
            if (actual_tool == want_tool) != (rule.get("kind") == "never"):
                agreed += 1
            else:
                disagreed += 1
        elif not (want_tool and rule.get("kind") == "never"):
            agreed += 1
        if d.get("need_status") == "met":
            met_after += 1

    return {
        "total_decisions": total,
        "would_fire": would_fire,
        "agreed": agreed,
        "disagreed": disagreed,
        "met_after": met_after,
    }


async def backtest_rule(
    tx: Tx,
    rule: dict[str, Any],
    *,
    limit: int = 500,
) -> dict[str, Any]:
    """Evaluate a candidate rule against stored ``decisions.snapshot`` rows."""
    where = [decisions.c.snapshot.isnot(None)]
    if rule.get("playbook_id"):
        where.append(decisions.c.situation_type == rule["playbook_id"])
    predicate_id = rule.get("ontology_predicate_id")
    predicate = await tx.get(ontology_predicates, predicate_id) if predicate_id else None
    if predicate and predicate["resolver_kind"] == "snapshot_fact":
        where.append(
            decisions.c.snapshot["meta"]["property_id"].astext
            == predicate["resolver_spec"].get("subject")
        )
    else:
        predicate = None
    rows = await tx.all(tx.select(decisions, *where).order_by(decisions.c.id.desc()).limit(limit))
    need_ids = sorted({int(r["need_id"]) for r in rows if r["need_id"]})
    need_statuses: dict[int, str] = {}
    if need_ids:
        for n in await tx.all(tx.select(needs, needs.c.id.in_(need_ids))):
            need_statuses[int(n["id"])] = n["status"]
    enriched = []
    for row in rows:
        snapshot = row["snapshot"]
        if predicate and isinstance(snapshot, dict):
            recorded_facts = dict(snapshot.get("facts") or {})
            property_id = (snapshot.get("meta") or {}).get("property_id")
            recorded_facts[predicate["slug"]] = resolve_snapshot_fact(
                dict(predicate), recorded_facts, property_id
            )
            snapshot = {**snapshot, "facts": recorded_facts}
        enriched.append(
            {
                "id": row["id"],
                "tool": row["tool"],
                "snapshot": snapshot,
                "need_status": need_statuses.get(int(row["need_id"])) if row["need_id"] else None,
            }
        )
    return backtest_snapshots(rule, enriched)
