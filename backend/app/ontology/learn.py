"""Stage 4 — Learn: paired Ontology + Playbook Rule proposals from Open-lane & takeover traces.

When an Open-lane case closes (or after staff takeover / wrong_team / wrong_rule feedback),
Gemini Tier 3 inspects the session trace and proposes:
  1. A ``draft`` ontology predicate and/or ``draft`` operational edge.
  2. A paired ``draft`` rule in ``playbook_rules`` linked via ``ontology_predicate_id``,
     held in ``draft`` until the admin certifies the predicate.
"""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy.exc import SQLAlchemyError

from app.db.models import cases, decisions, messages
from app.db.session import Tx
from app.llm.types import ModelOutput, Prompt, Turn
from app.ontology import ground as ontology_ground
from app.ontology import store as ontology_store
from app.ontology.schema import EdgeIn, PairedLearnProposal, PairedRuleDraft, PredicateIn
from app.rules import store as rule_store
from app.rules.schema import RuleIn


def _offline_paired_proposal(
    *,
    playbook_id: str | None,
    step: str | None,
    situation_type: str | None,
    reason: str,
    note: str,
    trace_text: str,
) -> PairedLearnProposal:
    hay = f"{situation_type or ''} {note} {trace_text}".lower()
    pb = playbook_id or "guest_question"

    if re.search(r"bed\s*bug|bettwanz|pest|ungeziefer|schädling", hay):
        return PairedLearnProposal(
            predicate=PredicateIn(
                slug="pest.bed_bugs_suspected",
                value_type="bool",
                allowed_values=[True, False],
                resolver_kind="observation_enum",
                resolver_spec={
                    "extraction_hint": "Guest or cleaner reports suspected bed bugs or bites."
                },
                scope_level="unit",
                visibility="admin",
                status="draft",
                evidence=[{"source_type": "learn", "source_ref": reason, "snippet": note[:180]}],
            ),
            edge=EdgeIn(
                from_type="fault_family",
                from_key="fault:bed_bugs",
                relation="blocks_ticket",
                to_type="ticket",
                to_key="ticket:departure_clean",
                params={"reason": "Hold departure clean until pest control clears the flat."},
                status="draft",
                evidence=[{"source_type": "learn", "source_ref": reason, "snippet": note[:180]}],
            ),
            rule=PairedRuleDraft(
                playbook_id=pb,
                step=step,
                kind="escalate",
                priority=75,
                when={"fact": "pest.bed_bugs_suspected", "is": True},
                then={
                    "team": "property_management_de",
                    "reason": "Suspected bed bugs: quarantine flat, coordinate owner entry, dispatch pest control",
                },
                why=f"Learned from {reason}: bed bug handling requires pest quarantine and PM coordination.",
            ),
        )

    if re.search(r"\bdog\b|\bpet\b|\bpets\b|\bhund\b|\bhaustier", hay):
        return PairedLearnProposal(
            predicate=PredicateIn(
                slug="guest.brings_pet",
                value_type="bool",
                allowed_values=[True, False],
                resolver_kind="observation_enum",
                resolver_spec={"extraction_hint": "Guest asks to bring a dog or other pet."},
                scope_level="reservation",
                visibility="guest",
                status="draft",
                evidence=[{"source_type": "learn", "source_ref": reason, "snippet": note[:180]}],
            ),
            edge=EdgeIn(
                from_type="situation",
                from_key="situation:pet_request",
                relation="requires_consent",
                to_type="party",
                to_key="property_owner",
                params={"reason": "Verify lease pet policy before approving pets."},
                status="draft",
                evidence=[{"source_type": "learn", "source_ref": reason, "snippet": note[:180]}],
            ),
            rule=PairedRuleDraft(
                playbook_id=pb,
                step=step,
                kind="say",
                priority=65,
                when={"fact": "guest.brings_pet", "is": True},
                then={
                    "must_say": "Check the certified property pet policy before confirming a pet stay"
                },
                why=f"Learned from {reason}: enforce lease pet policy over OTA text.",
            ),
        )

    if re.search(r"noise|lärm|police|polizei|party", hay):
        return PairedLearnProposal(
            predicate=PredicateIn(
                slug="noise.complaint_count",
                value_type="number",
                resolver_kind="fact_store",
                resolver_spec={
                    "attribute": "noise_complaint_count",
                    "default_value": 1,
                },
                scope_level="reservation",
                visibility="admin",
                status="draft",
                evidence=[{"source_type": "learn", "source_ref": reason, "snippet": note[:180]}],
            ),
            edge=EdgeIn(
                from_type="situation",
                from_key="situation:noise_complaint",
                relation="requires_proof",
                to_type="proof",
                to_key="staff_note",
                params={
                    "note": "Log neighbor/police noise complaint and escalate repeat incidents."
                },
                status="draft",
                evidence=[{"source_type": "learn", "source_ref": reason, "snippet": note[:180]}],
            ),
            rule=PairedRuleDraft(
                playbook_id=pb,
                step=step,
                kind="escalate",
                priority=70,
                when={"fact": "noise.complaint_count", "gte": 1},
                then={
                    "team": "property_management_de",
                    "reason": "Noise/police complaint requires immediate PM review",
                },
                why=f"Learned from {reason}: escalate noise complaints with incident tracking.",
            ),
        )

    slug_base = re.sub(r"[^a-z0-9]+", "_", (situation_type or reason or "custom").lower()).strip(
        "_"
    )
    slug = f"case.{slug_base[:40]}_detected"
    return PairedLearnProposal(
        predicate=PredicateIn(
            slug=slug,
            value_type="bool",
            allowed_values=[True, False],
            resolver_kind="observation_enum",
            resolver_spec={"extraction_hint": note[:160] or f"Signal for {slug_base}"},
            scope_level="case",
            visibility="admin",
            status="draft",
            evidence=[{"source_type": "learn", "source_ref": reason, "snippet": note[:180]}],
        ),
        rule=PairedRuleDraft(
            playbook_id=pb,
            step=step,
            kind="say",
            priority=55,
            when={"fact": slug, "is": True},
            then={"must_say": note.strip()[:160] if note.strip() else "Follow certified guidance"},
            why=f"Learned paired ontology predicate + rule from {reason}",
        ),
    )


async def propose_ontology_and_rule(
    tx: Tx,
    services: Any,
    *,
    case_id: int | None = None,
    playbook_id: str | None = None,
    step: str | None = None,
    situation_type: str | None = None,
    reason: str = "open_lane_closed",
    note: str = "",
    evidence_decision_ids: list[int] | None = None,
    tool: str | None = None,
    created_by: str = "agent",
) -> dict[str, Any]:
    """Propose a paired draft ontology predicate/edge + linked draft playbook rule."""
    ev_ids = list(evidence_decision_ids or [])
    trace_parts: list[str] = []
    if case_id is not None:
        c = await tx.get(cases, case_id)
        if c and c["title"]:
            trace_parts.append(f"Case title: {c['title']}")
        msgs = await tx.all(
            tx.select(messages, messages.c.case_id == case_id).order_by(messages.c.at).limit(10)
        )
        for m in msgs:
            trace_parts.append(f"{m['sender_type']}: {(m['text'] or '')[:200]}")
    if ev_ids:
        for did in ev_ids[-3:]:
            dec = await tx.get(decisions, did)
            if dec:
                trace_parts.append(f"Decision {did}: tool={dec['tool']} decided={dec['decided']}")
                tool = tool or dec["tool"]
    trace_text = "\n".join(trace_parts)

    pb_id = playbook_id or "guest_question"
    resolved_step = step
    if pb_id and not resolved_step:
        from app.playbooks import store as pb_store

        got = await pb_store.active(tx, pb_id)
        if got and got[1].steps:
            resolved_step = got[1].steps[0].step_id(0)

    baseline = _offline_paired_proposal(
        playbook_id=pb_id,
        step=resolved_step,
        situation_type=situation_type,
        reason=reason,
        note=note,
        trace_text=trace_text,
    )

    async def offline() -> ModelOutput:
        return ModelOutput(
            text=baseline.model_dump_json(),
            tool_calls=[],
            model="offline-ontology-learn",
            tier=0,
            data=baseline,
        )

    prop = baseline
    model_used = "offline-ontology-learn"
    if services and getattr(services, "llm", None):
        prompt = Prompt(
            system=(
                "Inspect an Open-lane case or staff takeover trace and propose a paired draft "
                "ontology predicate/edge plus a deterministic draft playbook rule referencing "
                "that predicate slug. Always set status='draft'.\n"
                "Rule grammar (anything else is rejected):\n"
                '- rule.when is a leaf {"fact": <predicate slug>, <op>: <value>} with exactly '
                "one op of is, in (a list), lt, gt, lte, gte; or "
                '{"all_of": [...]}, {"any_of": [...]} or {"not": {...}} over such leaves. '
                "At least one leaf must name predicate.slug.\n"
                "- kind say needs then.must_say (or then.must_not_say).\n"
                "- kind escalate needs then.team and then.reason.\n"
                "- kind wait needs then.minutes; kind require needs then.waiting_for.\n"
                'Example: when={"fact": "pest.bed_bugs_suspected", "is": true}, kind="escalate", '
                'then={"team": "property_management_de", "reason": "..."}.'
            ),
            turns=[
                Turn(
                    role="user",
                    text=(
                        f"playbook_id={pb_id}, step={resolved_step}, situation_type={situation_type}, "
                        f"reason={reason}, note={note}, tool={tool}\nTrace:\n{trace_text[:2000]}"
                    ),
                )
            ],
        )
        out = await services.llm.ask(
            3,
            prompt,
            schema=PairedLearnProposal,
            offline=offline,
            purpose="ontology_learn",
        )
        model_used = out.model
        if isinstance(out.data, PairedLearnProposal) and (
            out.data.predicate or out.data.edge or out.data.rule
        ):
            prop = out.data

    async def _write(p: PairedLearnProposal) -> tuple[Any, Any, Any]:
        """Write predicate, edge and rule together; the rule links to the predicate."""
        pred_row = edge_row = rule_row = None
        if p.predicate is not None:
            p.predicate.status = "draft"
            pred_row = await ontology_store.upsert_predicate(
                tx, p.predicate, services=services, preserve_certified=True
            )
        if p.edge is not None:
            p.edge.status = "draft"
            edge_row = await ontology_store.upsert_edge(
                tx, p.edge, services=services, preserve_certified=True
            )
        if p.rule is not None:
            r_pb = p.rule.playbook_id or pb_id
            r_step = p.rule.step or resolved_step
            rule_row = await rule_store.create_rule(
                tx,
                services,
                RuleIn(
                    playbook_id=None if p.rule.kind == "rank" else r_pb,
                    step=None if p.rule.kind == "rank" else r_step,
                    kind=p.rule.kind,
                    priority=p.rule.priority,
                    when=p.rule.when,
                    then=p.rule.then,
                    why=p.rule.why or f"Paired ontology rule from {reason}",
                    evidence=ev_ids,
                    ontology_predicate_id=int(pred_row["id"]) if pred_row else None,
                ),
                created_by=created_by,
                status="draft",
                run_backtest=True,
            )
        return pred_row, edge_row, rule_row

    rejected: list[str] = []
    rows: tuple[Any, Any, Any] | None = None
    if prop is not baseline:
        rejected = _check_paired(prop)
        if not rejected:
            # The model's proposal is untrusted: try it in a savepoint, keep the baseline on error.
            try:
                async with tx.conn.begin_nested():
                    rows = await _write(prop)
            except (
                rule_store.RuleError,
                ontology_store.OntologyError,
                ValueError,
                SQLAlchemyError,
            ) as exc:
                rejected = list(getattr(exc, "errors", None) or [str(exc)])
                # A rolled-back predicate may have been read into the ontology cache.
                ontology_ground.invalidate(tx.org)
    if rows is None:
        if prop is not baseline:
            model_used = "offline-ontology-learn"
        rows = await _write(baseline)
    pred_row, edge_row, rule_row = rows

    return {
        "model": model_used,
        "predicate": dict(pred_row) if pred_row else None,
        "edge": dict(edge_row) if edge_row else None,
        "rule": dict(rule_row) if rule_row else None,
        **({"rejected": rejected} if rejected else {}),
    }


def _leaf_facts(node: Any) -> set[str]:
    """Every fact a ``when`` condition names, under all_of, any_of and not."""
    if not isinstance(node, dict):
        return set()
    if "fact" in node:
        return {node["fact"]} if isinstance(node["fact"], str) else set()
    out: set[str] = set()
    for key in ("all_of", "any_of"):
        for item in node.get(key) or []:
            out |= _leaf_facts(item)
    return out | _leaf_facts(node.get("not"))


def _check_paired(prop: PairedLearnProposal) -> list[str]:
    """A model proposal must pair a predicate with a rule whose condition names it."""
    if prop.predicate is None or prop.rule is None:
        return ["proposal needs both a predicate and a rule"]
    if prop.predicate.slug not in _leaf_facts(prop.rule.when):
        return [f"rule.when has no leaf with fact {prop.predicate.slug!r}"]
    return []
