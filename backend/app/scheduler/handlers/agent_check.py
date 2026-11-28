"""``agent_check``: runs a plain-language instruction against a case and emits a finding
when its condition holds (plan section 21), so a new kind of check needs no deploy.

It needs a model. Without one it reports ``skipped`` and does not fail the task.
"""

from typing import Any

from pydantic import BaseModel

from app.db.models import cases, conversations, faults, messages
from app.scheduler.handlers.base import add_finding, emit_finding, result

TIER = 1


class Verdict(BaseModel):
    holds: bool
    summary: str = ""


async def _context(tx: Any, case_id: int | None, fault_id: int | None = None) -> str:
    if not case_id and fault_id:
        fault = await tx.get(faults, int(fault_id))
        if fault is None:
            return f"Fault {fault_id} does not exist."
        return (
            f"Fault {fault['id']}: {fault['symptom']}; kind {fault['kind']}, scope {fault['scope']} "
            f"{fault['scope_id']}, status {fault['status']}, eta {fault['eta_at']} ({fault['eta_status']})."
        )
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
    from app.llm.gemini import model_turn
    from app.llm.types import Prompt, Turn
    from app.tools.names import READ_TOOLS
    from app.tools.registry import ToolCtx, ToolError, registry

    params = task["params"] or {}
    instruction = (params.get("instruction") or "").strip()
    if not instruction:
        return result(skipped="no instruction")
    case_id = params.get("case_id") or task["case_id"]
    fault_id = params.get("fault_id") or task["fault_id"]
    async with services.db.tx() as tx:
        context = await _context(tx, case_id, fault_id)
        case_row = await tx.get(cases, int(case_id)) if case_id else None
        fault_row = await tx.get(faults, int(fault_id)) if fault_id else None

    read_tools = [t for t in registry.tools.values() if t.name in READ_TOOLS]
    prompt = Prompt(
        system=(
            "You run a scheduled check for a short-term rental operations team. You may call "
            "read tools to verify live records before deciding. Answer whether the instruction's "
            "condition holds now, with a one-sentence summary that cites the records. Do not invent facts."
        ),
        turns=[
            Turn(
                role="user",
                text=f"Now: {services.now().isoformat()}\nInstruction: {instruction}\n\n{context}",
            )
        ],
    )
    if read_tools:
        ctx = ToolCtx(
            services=services,
            session={"id": 0},  # type: ignore[arg-type]
            case=case_row,
            fault=fault_row,
            actor={"type": "agent", "task_id": task["id"]},
        )
        for _ in range(3):
            step_out = await llm.ask(
                TIER,
                prompt,
                tools=read_tools,
                case_id=int(case_id or 0),
                purpose="agent_check_read",
            )
            if not step_out.tool_calls:
                break
            prompt.turns.append(model_turn(step_out))
            async with services.db.tx() as tx:
                for tc in step_out.tool_calls:
                    try:
                        tool = registry.get(tc.name)
                        if tool.kind != "read":
                            res: dict[str, Any] = {"error": "only read tools allowed"}
                        else:
                            args_m = registry.validate(tc.name, tc.args)
                            res = await tool.run(ctx, tx, args_m)
                    except ToolError as exc:
                        res = {"error": str(exc)}
                    prompt.turns.append(
                        Turn(
                            role="tool",
                            tool_name=tc.name,
                            tool_call_id=tc.id or None,
                            tool_result=res,
                        )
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
