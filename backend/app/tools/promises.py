"""Promises: every promise has a clock time (plan section 10)."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel

from app.db.models import promises
from app.db.session import Tx
from app.tools.registry import ToolCtx, ToolError, registry


class MakePromise(BaseModel):
    text: str
    due_at: datetime
    to_whom: str = "guest"


@registry.register(
    "make_promise",
    MakePromise,
    description="Record a promise with its clock time; the engine keeps its deadline.",
    group="promises",
)
async def make_promise(ctx: ToolCtx, tx: Tx, args: MakePromise) -> dict[str, Any]:
    if args.due_at.utcoffset() is None:
        raise ToolError("due_at needs a time zone")
    if args.due_at <= ctx.now():
        raise ToolError("A promise must be in the future")
    row = await tx.insert(
        promises,
        {
            "case_id": ctx.case_id,
            "reservation_id": ctx.case["reservation_id"] if ctx.case else None,
            "to_whom": args.to_whom,
            "text": args.text,
            "due_at": args.due_at,
            "made_by": "agent",
            "source_ref": f"session:{ctx.session_id}",
        },
    )
    return {"promise_id": row["id"], "due_at": row["due_at"].isoformat()}
