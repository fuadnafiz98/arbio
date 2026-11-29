"""A rolling summary of older turns when the unsummarised part passes a budget (section 9)."""

from typing import Any

from app.agent.session import transcript
from app.db.models import agent_sessions
from app.llm.types import ModelOutput, Prompt, Turn

BUDGET_CHARS = 24000


async def maybe_summarise(services: Any, session_id: int) -> None:
    async with services.db.tx() as tx:
        s = await tx.get(agent_sessions, session_id)
        if s is None:
            return
        rows = await transcript(tx, session_id, after_seq=s["summary_upto_seq"], limit=500)
    text = "\n".join(
        f"[{r['seq']}] {r['role']}{(' ' + r['tool']) if r['tool'] else ''}: {r['text'] or ''}"
        for r in rows
    )
    if len(text) < BUDGET_CHARS or len(rows) < 30:
        return
    keep = rows[-20:]
    older = rows[:-20]
    body = "\n".join(
        f"[{r['seq']}] {r['role']}{(' ' + r['tool']) if r['tool'] else ''}: {(r['text'] or '')[:200]}"
        for r in older
    )

    async def offline() -> ModelOutput:
        lines = [ln for ln in body.splitlines() if " tool_result " not in ln][-40:]
        return ModelOutput(
            text="Earlier in this session:\n" + "\n".join(lines),
            tool_calls=[],
            model="offline-policy",
            tier=0,
        )

    out = await services.llm.ask(
        1,
        Prompt(
            system="Summarise this agent session for the next turn: decisions, promises with times, what is waited for.",
            turns=[Turn(role="user", text=body)],
        ),
        offline=offline,
        session_id=session_id,
        purpose="summary",
    )
    prev = s["summary"] or ""
    async with services.db.tx() as tx:
        await tx.set(
            agent_sessions,
            session_id,
            summary=(prev + "\n" + (out.text or "")).strip()[-8000:],
            summary_upto_seq=keep[0]["seq"] - 1,
        )
