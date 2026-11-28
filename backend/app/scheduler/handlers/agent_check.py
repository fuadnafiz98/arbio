"""``agent_check``: runs a plain-language instruction against a case and emits a finding
when its condition holds (plan section 21), so a new kind of check needs no deploy.

It needs a model. Without one it reports ``skipped`` and does not fail the task.
"""

from typing import Any

from pydantic import BaseModel

from app.db.models import cases, conversations, messages
from app.scheduler.handlers.base import add_finding, emit_finding, result

TIER = 1


class Verdict(BaseModel):
    holds: bool
    summary: str = ""


async def _context(tx: Any, case_id: int | None) -> str:
    if not case_id:
        return "No case is attached."
    case = await tx.get(cases, int(case_id))
    if case is None:
        return f"Case {case_id} does not exist."
    lines = [
        f"Case {case['id']}: {case['title'] or ''}; status {case['status']}, mode {case['mode']}, "
        f"priority {case['priority']}, last guest message {case['last_guest_message_at']}, "
        f"last reply {case['last_reply_at']}, first reply due {case['first_reply_due_at']}."
    ]
    if case["reservation_id"]:
        convs = [
            c["id"]
            for c in await tx.all(
                tx.select(conversations, conversations.c.reservation_id == case["reservation_id"])
            )
        ]
        if convs:
            recent = await tx.all(
                tx.select(messages, messages.c.conversation_id.in_(convs))
                .order_by(messages.c.at.desc(), messages.c.id.desc())
                .limit(12)
            )
            for m in reversed(recent):
                lines.append(f"[{m['at'].isoformat()}] {m['sender_type']}: {m['text'][:400]}")
    return "\n".join(lines)


async def run(services: Any, task: Any) -> dict[str, Any]:
    llm = getattr(services, "llm", None)
    if llm is None or not llm.available(TIER):
        return result(skipped="no model")
    from app.llm.types import Prompt, Turn

    params = task["params"] or {}
    instruction = (params.get("instruction") or "").strip()
    if not instruction:
        return result(skipped="no instruction")
    case_id = params.get("case_id") or task["case_id"]
    async with services.db.tx() as tx:
        context = await _context(tx, case_id)
    prompt = Prompt(
        system=(
            "You run a scheduled check for a short-term rental operations team. Read the "
            "instruction and the records. Answer whether the instruction's condition holds "
            "now, with a one-sentence summary that cites the records. Do not invent facts."
        ),
        turns=[
            Turn(
                role="user",
                text=f"Now: {services.now().isoformat()}\nInstruction: {instruction}\n\n{context}",
            )
        ],
    )
    out = await llm.ask(
        TIER, prompt, schema=Verdict, case_id=int(case_id or 0), purpose="agent_check"
    )
    verdict = out.data if isinstance(out.data, Verdict) else None
    if verdict is None or not verdict.holds:
        return result(holds=False)
    async with services.db.tx() as tx:
        finding = await add_finding(
            tx,
            services,
            task,
            check="agent_check",
            dedupe_key=f"agent_check:{task['id']}:{task['run_count']}",
            summary=verdict.summary or instruction,
            subject_ref=f"task:{task['id']}",
            proof=[f"task:{task['id']}"],
            case_id=int(case_id) if case_id else None,
            fault_id=task["fault_id"],
        )
        if finding is None:
            return result(holds=True)
        refs = {
            "task_id": task["id"],
            "case_id": int(case_id) if case_id else None,
            "fault_id": task["fault_id"],
            "instruction": instruction,
            "summary": verdict.summary,
            "situation_type": None,
        }
        events = await emit_finding(tx, services, finding, refs)
    return result(int(events), 1, holds=True)
