"""Playbook tools. A running need keeps its version; proposals only create drafts."""

from typing import Any

from pydantic import BaseModel

from app.db.models import needs
from app.db.session import Tx
from app.playbooks import store
from app.tools.registry import ToolCtx, ToolError, registry


async def _need(ctx: ToolCtx, tx: Tx, need_id: int | None):
    nid = need_id or (ctx.need["id"] if ctx.need else None)
    row = await tx.get(needs, nid) if nid else None
    if not row or (ctx.case and row["case_id"] != ctx.case["id"]):
        raise ToolError("No such need in this case")
    return row


class StartPlaybook(BaseModel):
    playbook_id: str
    need_id: int | None = None


@registry.register(
    "start_playbook",
    StartPlaybook,
    description="Start a playbook for a need; the need keeps this version.",
    group="playbook",
)
async def start_playbook(ctx: ToolCtx, tx: Tx, args: StartPlaybook) -> dict[str, Any]:
    need = await _need(ctx, tx, args.need_id)
    got = await store.active(tx, args.playbook_id)
    if not got:
        raise ToolError("Unknown playbook")
    row, body = got
    await tx.set(
        needs,
        need["id"],
        playbook_id=args.playbook_id,
        playbook_version_id=row["id"],
        step=0,
        proof=body.proof.model_dump(exclude_none=True),
    )
    await store.count(tx, row["id"], "uses")
    return {"need_id": need["id"], "playbook": args.playbook_id, "version": row["version"]}


class AdvanceStep(BaseModel):
    step: int
    note: str = ""
    need_id: int | None = None


@registry.register(
    "advance_step",
    AdvanceStep,
    description="Record that a need moved to a step of its playbook.",
    group="playbook",
)
async def advance_step(ctx: ToolCtx, tx: Tx, args: AdvanceStep) -> dict[str, Any]:
    need = await _need(ctx, tx, args.need_id)
    await tx.set(needs, need["id"], step=args.step, hypothesis=args.note or need["hypothesis"])
    return {"need_id": need["id"], "step": args.step}


class SwitchPlaybook(BaseModel):
    playbook_id: str
    reason: str
    need_id: int | None = None


@registry.register(
    "switch_playbook",
    SwitchPlaybook,
    description="Switch a need to another playbook when the first one does not fit.",
    group="playbook",
)
async def switch_playbook(ctx: ToolCtx, tx: Tx, args: SwitchPlaybook) -> dict[str, Any]:
    need = await _need(ctx, tx, args.need_id)
    got = await store.active(tx, args.playbook_id)
    if not got:
        raise ToolError("Unknown playbook")
    row, body = got
    await tx.set(
        needs,
        need["id"],
        playbook_id=args.playbook_id,
        playbook_version_id=row["id"],
        situation_type=args.playbook_id,
        step=0,
        proof=body.proof.model_dump(exclude_none=True),
        changes_if=args.reason,
    )
    await store.count(tx, need["playbook_version_id"], "corrections")
    return {"need_id": need["id"], "playbook": args.playbook_id}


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
