"""Playbook and rule tools (plan section 10).

The model cannot start, advance or switch a playbook; code owns the path (section 8).
Proposals only create drafts for review and backtesting.
"""

from typing import Any

from pydantic import BaseModel, Field

from app.db.models import feedback, needs
from app.db.session import Tx
from app.tools.registry import ToolCtx, ToolError, registry


class ProposeRule(BaseModel):
    playbook_id: str | None = None
    step: str | None = None
    kind: str = "say"
    priority: int = Field(default=50, ge=0, le=1000)
    when: dict[str, Any] = Field(default_factory=dict)
    then: dict[str, Any] = Field(default_factory=dict)
    why: str
    evidence_decision_ids: list[int] = Field(default_factory=list)


@registry.register(
    "propose_rule",
    ProposeRule,
    description=(
        "Propose a new playbook rule; it is validated by code, backtested against past "
        "snapshots, and enters as a draft."
    ),
    group="playbook",
)
async def propose_rule(ctx: ToolCtx, tx: Tx, args: ProposeRule) -> dict[str, Any]:
    from app.rules import store as rule_store

    try:
        row = await rule_store.create_rule(
            tx,
            ctx.services,
            {
                "playbook_id": args.playbook_id,
                "step": args.step,
                "kind": args.kind,
                "priority": args.priority,
                "when": args.when,
                "then": args.then,
                "why": args.why,
                "evidence": args.evidence_decision_ids,
            },
            created_by="agent",
            status="draft",
            run_backtest=True,
        )
    except rule_store.RuleError as exc:
        raise ToolError(f"Rule failed checks: {exc}") from exc
    return {
        "rule_id": row["id"],
        "status": row["status"],
        "backtest": row["backtest"],
    }


class ProposePlaybookChange(BaseModel):
    playbook_id: str
    reason: str
    notes: list[str] = []
    evidence_decision_ids: list[int] = []


@registry.register(
    "propose_playbook_change",
    ProposePlaybookChange,
    description="Propose a new version of a playbook; it enters as a draft for a person.",
    group="playbook",
)
async def propose_playbook_change(
    ctx: ToolCtx, tx: Tx, args: ProposePlaybookChange
) -> dict[str, Any]:
    from app.playbooks.improve import propose_version

    try:
        row = await propose_version(
            tx,
            ctx.services,
            playbook_id=args.playbook_id,
            reason="other",
            notes=[args.reason, *args.notes],
            evidence_decision_ids=args.evidence_decision_ids,
        )
    except LookupError as exc:
        raise ToolError("Unknown playbook") from exc
    return {"version_id": row["id"], "version": row["version"], "status": row["status"]}


class PlaybookDoesNotFit(BaseModel):
    reason: str
    need_id: int | None = None


@registry.register(
    "playbook_does_not_fit",
    PlaybookDoesNotFit,
    description=(
        "Move the current need from the constrained lane to the open lane when the active "
        "playbook does not fit this situation; stored as feedback."
    ),
    group="playbook",
)
async def playbook_does_not_fit(
    ctx: ToolCtx, tx: Tx, args: PlaybookDoesNotFit
) -> dict[str, Any]:
    nid = args.need_id or (ctx.need["id"] if ctx.need else None)
    if nid:
        row = await tx.get(needs, nid)
        if row is None or (ctx.case and row["case_id"] != ctx.case["id"]):
            raise ToolError("No such need in this case")
        await tx.set(needs, nid, lane="open", changes_if=args.reason)
    ctx.marked_not_fit = True
    await tx.insert(
        feedback,
        {
            "case_id": ctx.case_id,
            "from_type": "agent",
            "from_sub": f"session:{ctx.session_id}",
            "reason": "wrong_playbook",
            "note": args.reason,
            "effects": [{"kind": "lane_drop", "to": "open", "need_id": nid}],
            "at": ctx.now(),
        },
    )
    return {"need_id": nid, "lane": "open", "reason": args.reason}


class FinishTurn(BaseModel):
    summary: str = ""


@registry.register(
    "finish_turn",
    FinishTurn,
    description="End the current turn in a model lane once no more tool calls are needed.",
    group="playbook",
)
async def finish_turn(ctx: ToolCtx, tx: Tx, args: FinishTurn) -> dict[str, Any]:
    return {"finished": True, "summary": args.summary}
