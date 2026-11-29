"""Scheduler handlers, by name (plan section 21).

A handler is ``async def run(services, task_row) -> dict`` returning at least
``{"events": n, "findings": n}``. Handlers write findings and emit events; they never
act on a stay themselves.
"""

from collections.abc import Awaitable, Callable
from typing import Any

from app.db.models import scheduled_tasks
from app.db.session import Tx
from app.operating_lessons.review import run_scheduled as run_operating_lesson_review
from app.scheduler.handlers import (
    agent_check,
    booking_overlap,
    commitments,
    fault_impacts,
    lock_health,
    mailbox,
    operations_plan,
    promises_due,
    queue_wait,
    stay_lifecycle,
    unanswered,
    vendor_coverage,
    wake_session,
    weather_watch,
)

Handler = Callable[[Any, Any], Awaitable[dict[str, Any]]]

HANDLERS: dict[str, Handler] = {
    "booking_overlap": booking_overlap.run,
    "lock_health": lock_health.run,
    "unanswered": unanswered.run,
    "mailbox": mailbox.run,
    "commitments": commitments.run,
    "promises_due": promises_due.run,
    "queue_wait": queue_wait.run,
    "vendor_coverage": vendor_coverage.run,
    "fault_impacts": fault_impacts.run,
    "wake_session": wake_session.run,
    "agent_check": agent_check.run,
    "operating_lesson_review": run_operating_lesson_review,
    "operations_plan": operations_plan.run,
    "weather_watch": weather_watch.run,
    "stay_lifecycle": stay_lifecycle.run,
}


async def startup_sweep(services: Any) -> list[dict[str, Any]]:
    """Run every protected check once over the whole pack, now (section 21).

    The seeds put ``next_run_at`` on the first base-schedule time after the snapshot, so
    the sweep sets a one-off override at ``now``; after the run each check returns to
    its base schedule. That is what finds problems older than the first event, such as
    Thursday's double booking and the promise from 12 November.
    """
    from app.scheduler.loop import tick

    now = services.now()
    async with services.db.tx() as tx:
        await tx.execute(
            tx.update(
                scheduled_tasks,
                scheduled_tasks.c.protected.is_(True),
                scheduled_tasks.c.enabled.is_(True),
            ).values(override_next_run_at=now, override_reason="startup sweep")
        )
    return await tick(services)


async def end_tasks_for(
    tx: Tx, *, case_id: int | None = None, fault_id: int | None = None, reason: str
) -> int:
    """Disable the open tasks of a case or fault when it closes (section 21)."""
    if case_id is None and fault_id is None:
        return 0
    col = scheduled_tasks.c.case_id if case_id is not None else scheduled_tasks.c.fault_id
    res = await tx.execute(
        tx.update(
            scheduled_tasks,
            col == (case_id if case_id is not None else fault_id),
            scheduled_tasks.c.protected.is_(False),
            scheduled_tasks.c.enabled.is_(True),
        ).values(enabled=False, reason=reason)
    )
    return res.rowcount or 0


__all__ = ["HANDLERS", "end_tasks_for", "startup_sweep"]
