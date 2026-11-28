"""Knowledge tools: fixes go to the entry's owner; a disputed fact is marked, not changed."""

from typing import Any

from pydantic import BaseModel

from app.db.models import knowledge, knowledge_fixes
from app.db.session import Tx
from app.facts import store as fact_store
from app.tools.registry import ToolCtx, ToolError, registry


class ProposeKnowledgeFix(BaseModel):
    source_ref: str
    proposed_text: str
    evidence: list[str] = []
    fact_id: int | None = None


@registry.register(
    "propose_knowledge_fix",
    ProposeKnowledgeFix,
    description="Propose a correction to a knowledge entry or note; it goes to the entry's owner.",
    group="knowledge",
)
async def propose_knowledge_fix(ctx: ToolCtx, tx: Tx, args: ProposeKnowledgeFix) -> dict[str, Any]:
    entry = await tx.get(knowledge, args.source_ref)
    current = entry["body"] if entry else ""
    if not entry and not args.source_ref.endswith(":notes"):
        raise ToolError("Unknown source")
    row = await tx.insert(
        knowledge_fixes,
        {
            "source_ref": args.source_ref,
            "fact_id": args.fact_id,
            "owner_person": entry["created_by"] if entry else None,
            "current_text": current,
            "proposed_text": args.proposed_text,
            "evidence": args.evidence,
            "affected_stays": [ctx.case["reservation_id"]]
            if ctx.case and ctx.case["reservation_id"]
            else [],
        },
    )
    return {"knowledge_fix_id": row["id"], "status": "pending"}


class MarkFactDisputed(BaseModel):
    subject: str
    attribute: str
    value: str | None = None
    source_ref: str
    reason: str


@registry.register(
    "mark_fact_disputed",
    MarkFactDisputed,
    description="Record that a source disputes a fact; the fact is no longer stated as confirmed.",
    group="knowledge",
)
async def mark_fact_disputed(ctx: ToolCtx, tx: Tx, args: MarkFactDisputed) -> dict[str, Any]:
    fact = await fact_store.add_source(
        tx,
        subject=args.subject,
        attribute=args.attribute,
        value=args.value or f"disputed: {args.reason}",
        source_type="dispute",
        source_ref=args.source_ref,
        source_at=ctx.now(),
        note=args.reason,
    )
    return {"fact_id": fact["id"], "status": fact["status"]}
