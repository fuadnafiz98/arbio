"""``wake_session``: wakes one case or fault session with a note, such as "check whether
Sophie accepted" (plan section 21). Emits one ``timer`` event per run."""

from typing import Any

from app.db.models import cases, faults
from app.events.envelope import internal
from app.events.queue import enqueue
from app.scheduler.handlers.base import result


async def run(services: Any, task: Any) -> dict[str, Any]:
    params = task["params"] or {}
    case_id = params.get("case_id") or task["case_id"]
    fault_id = params.get("fault_id") or task["fault_id"]
    note = params.get("note") or task["reason"] or task["name"]
    async with services.db.tx() as tx:
        # Tasks end with their case or fault (section 21): a closed one is not woken.
        if case_id:
            case = await tx.get(cases, int(case_id))
            if case is None or case["status"] == "closed":
                return result(skipped="case closed")
        if fault_id:
            fault = await tx.get(faults, int(fault_id))
            if fault is None or fault["status"] == "closed":
                return result(skipped="fault closed")
        _, duplicate = await enqueue(
            tx,
            services,
            internal(
                "timer",
                services.now(),
                {
                    "session_id": params.get("session_id"),
                    "case_id": case_id,
                    "fault_id": fault_id,
                    "note": note,
                    "task_id": task["id"],
                },
                note,
                dedupe=f"task:{task['id']}:{task['run_count']}",
            ),
        )
    return result(0 if duplicate else 1, 0)
