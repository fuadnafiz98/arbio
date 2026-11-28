"""Learning new rules from rule gaps, feedback, and takeovers (plan section 15)."""

from typing import Any

from pydantic import BaseModel, Field

from app.db.models import decisions
from app.db.session import Row, Tx
from app.llm.types import ModelOutput, Prompt, Turn
from app.rules import store as rule_store
from app.rules.schema import RuleIn, RuleKind


class RuleProposal(BaseModel):
    playbook_id: str | None = None
    step: str | None = None
    kind: RuleKind = "say"
    priority: int = Field(default=50, ge=0, le=1000)
    when: dict[str, Any] = Field(default_factory=dict)
    then: dict[str, Any] = Field(default_factory=dict)
    why: str = ""


def _offline_proposal(
    *,
    playbook_id: str | None,
    step: str | None,
    reason: str,
    note: str,
    tool: str | None,
    snapshot: dict[str, Any] | None,
) -> RuleProposal:
    if reason == "wrong_rank":
        return RuleProposal(
            playbook_id=None,
            step=None,
            kind="rank",
            priority=50,
            when={"fact": "case.minutes_overdue", "gt": 0},
            then={"weight": 20, "reason": note or "admin rank adjustment"},
            why=f"Rank adjustment from feedback: {note or reason}",
        )
    if reason == "wrong_message":
        return RuleProposal(
            playbook_id=playbook_id,
            step=step,
            kind="say",
            priority=60,
            when={},
            then={"must_not_say": note.strip()[:120] if note else "unconfirmed claim"},
            why=f"Learned from feedback ({reason}): {note or 'avoid wrong statement'}",
        )
    if reason == "wrong_rule" and tool:
        return RuleProposal(
            playbook_id=playbook_id,
            step=step,
            kind="never",
            priority=80,
            when={},
            then={"tool": tool},
            why=f"Learned from wrong_rule feedback: {note or tool}",
        )
    if tool:
        return RuleProposal(
            playbook_id=playbook_id,
            step=step,
            kind="do",
            priority=50,
            when={},
            then={"tool": tool, "args": {}},
            why=f"Learned from {reason}: {note or tool}",
        )
    return RuleProposal(
        playbook_id=playbook_id,
        step=step,
        kind="say",
        priority=50,
        when={},
        then={"must_say": note.strip()[:160] if note else "Follow the updated guidance"},
        why=f"Learned from {reason}: {note or 'staff feedback'}",
    )


async def propose_rule(
    tx: Tx,
    services: Any,
    *,
    playbook_id: str | None,
    step: str | None,
    reason: str,
    note: str,
    evidence_decision_ids: list[int],
    created_by: str = "agent",
    tool: str | None = None,
) -> Row | None:
    """Draft a candidate rule, validate it, backtest it, and store it as ``draft``."""
    snap: dict[str, Any] | None = None
    if evidence_decision_ids:
        dec = await tx.get(decisions, evidence_decision_ids[-1])
        if dec:
            snap = dec["snapshot"]
            tool = tool or dec["tool"]

    if playbook_id and not step:
        from app.playbooks import store as pb_store

        got = await pb_store.active(tx, playbook_id)
        if got and got[1].steps:
            step = got[1].steps[0].step_id(0)

    async def offline() -> ModelOutput:
        prop = _offline_proposal(
            playbook_id=playbook_id,
            step=step,
            reason=reason,
            note=note,
            tool=tool,
            snapshot=snap,
        )
        return ModelOutput(
            text=prop.model_dump_json(), tool_calls=[], model="offline-policy", tier=0, data=prop
        )

    prompt = Prompt(
        system=(
            "Propose one deterministic playbook rule as JSON (playbook_id, step, kind, priority, "
            "when, then, why) using only known vocabulary facts and tools. Keep conditions minimal."
        ),
        turns=[
            Turn(
                role="user",
                text=(
                    f"playbook_id={playbook_id}, step={step}, reason={reason}, note={note}, "
                    f"tool={tool}, snapshot={snap}"
                ),
            )
        ],
    )
    out = await services.llm.ask(
        3, prompt, schema=RuleProposal, offline=offline, purpose="rule_proposal"
    )
    prop: RuleProposal = (
        out.data
        if isinstance(out.data, RuleProposal)
        else _offline_proposal(
            playbook_id=playbook_id,
            step=step,
            reason=reason,
            note=note,
            tool=tool,
            snapshot=snap,
        )
    )
    if reason != "wrong_rank":
        prop.playbook_id = playbook_id
        prop.step = step
    else:
        prop.playbook_id = None
        prop.step = None
        prop.kind = "rank"

    try:
        return await rule_store.create_rule(
            tx,
            services,
            RuleIn(
                playbook_id=prop.playbook_id,
                step=prop.step,
                kind=prop.kind,
                priority=prop.priority,
                when=prop.when,
                then=prop.then,
                why=prop.why or f"Proposed from {reason}",
                evidence=evidence_decision_ids,
            ),
            created_by=created_by,
            status="draft",
            run_backtest=True,
        )
    except rule_store.RuleError:
        # Fall back to deterministic safe proposal if the model proposed an invalid rule.
        fb = _offline_proposal(
            playbook_id=playbook_id,
            step=step,
            reason=reason,
            note=note,
            tool=tool,
            snapshot=snap,
        )
        try:
            return await rule_store.create_rule(
                tx,
                services,
                RuleIn(
                    playbook_id=fb.playbook_id,
                    step=fb.step,
                    kind=fb.kind,
                    priority=fb.priority,
                    when=fb.when,
                    then=fb.then,
                    why=fb.why,
                    evidence=evidence_decision_ids,
                ),
                created_by=created_by,
                status="draft",
                run_backtest=True,
            )
        except rule_store.RuleError:
            return None
