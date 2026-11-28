"""Agent tools: scheduling (plan section 21).

The agent may schedule ``wake_session`` and ``agent_check`` tasks tied to its own case
or fault, move or cancel those, and bring a protected check earlier. It can never push
a protected check later or switch it off: a model must not be able to silence a safety
check. Every change stores the reason the model gave.
"""

import re
from datetime import datetime, time, timedelta
from typing import Any, Literal
from zoneinfo import ZoneInfo

import sqlalchemy as sa
from pydantic import BaseModel, Field

from app.db.models import scheduled_tasks
from app.db.session import Row, Tx
from app.scheduler.loop import cron_next, effective, next_run, parse_duration
from app.tools.registry import ToolCtx, ToolError, registry

BERLIN = ZoneInfo("Europe/Berlin")
MAX_OPEN_TASKS = 10
MIN_INTERVAL = timedelta(minutes=5)
AGENT_HANDLERS = ("wake_session", "agent_check")
_CLOCK = re.compile(r"^\d{1,2}:\d{2}$")


class ScheduleTaskArgs(BaseModel):
    handler: Literal["wake_session", "agent_check"] = Field(
        description="wake_session wakes this session with the note; agent_check runs the "
        "instruction and wakes the session only if its condition holds"
    )
    schedule_kind: Literal["once", "interval", "cron"] = "once"
    schedule_value: str = Field(
        description="once: a time (2026-11-28T11:15:00+01:00, or 11:15 for today); "
        "interval: a duration of at least 5m (15m, 2h); cron: 5 fields, Europe/Berlin"
    )
    note: str | None = Field(default=None, description="What to check when woken")
    instruction: str | None = Field(default=None, description="The condition, for agent_check")
    name: str | None = None
    max_runs: int | None = Field(default=None, ge=1, le=100)
    reason: str = Field(min_length=3, description="Why this task exists")


class RescheduleArgs(BaseModel):
    task: int | str = Field(description="Task id or name, such as lock_health")
    at: str = Field(description="New time of the next run: ISO time with offset, or HH:MM today")
    reason: str = Field(min_length=3)


class CancelArgs(BaseModel):
    task: int | str = Field(description="Id or name of one of this session's own tasks")
    reason: str = Field(min_length=3)


def parse_at(value: str, now: datetime) -> datetime:
    """An ISO time (naive means Europe/Berlin) or ``HH:MM``, the next such time today."""
    text = value.strip()
    try:
        if _CLOCK.match(text):
            local = now.astimezone(BERLIN)
            at = datetime.combine(local.date(), time.fromisoformat(text.zfill(5)), BERLIN)
            return at if at > now else at + timedelta(days=1)
        at = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ToolError(f"Not a time: {value!r}. Use 2026-11-28T11:15:00+01:00 or 11:15") from exc
    return at if at.tzinfo else at.replace(tzinfo=BERLIN)


def describe(task: Row) -> dict[str, Any]:
    def iso(v: datetime | None) -> str | None:
        return v.astimezone(BERLIN).isoformat() if v else None

    return {
        "id": task["id"],
        "name": task["name"],
        "handler": task["handler"],
        "schedule_kind": task["schedule_kind"],
        "schedule_value": task["schedule_value"],
        "next_run_at": iso(task["next_run_at"]),
        "override_next_run_at": iso(task["override_next_run_at"]),
        "effective_next_run_at": iso(effective(task)),
        "protected": task["protected"],
        "enabled": task["enabled"],
        "case_id": task["case_id"],
        "fault_id": task["fault_id"],
        "reason": task["override_reason"] or task["reason"],
    }


def _subject(ctx: ToolCtx) -> tuple[int | None, int | None]:
    if ctx.case is not None:
        return ctx.case_id, None
    if ctx.fault is not None:
        return None, ctx.fault_id
    raise ToolError("Tasks belong to a case or a fault; this session has neither")


def owns(ctx: ToolCtx, task: Row) -> bool:
    if task["protected"]:
        return False
    if ctx.case is not None and task["case_id"] == ctx.case_id:
        return True
    return ctx.fault is not None and task["fault_id"] == ctx.fault_id


def check_frequency(kind: str, value: str, now: datetime) -> str:
    """Validate the schedule against the agent's limits; returns the value to store."""
    if kind == "interval":
        try:
            every = parse_duration(value)
        except ValueError as exc:
            raise ToolError(str(exc)) from exc
        if every < MIN_INTERVAL:
            raise ToolError("No interval under five minutes")
        return value.strip()
    if kind == "cron":
        try:
            t = cron_next(value, now)
            for _ in range(24):
                nxt = cron_next(value, t)
                if nxt - t < MIN_INTERVAL:
                    raise ToolError("This cron runs more often than every five minutes")
                t = nxt
        except ValueError as exc:
            raise ToolError(f"Not a cron expression: {exc}") from exc
        return value.strip()
    at = parse_at(value, now)
    if at <= now:
        raise ToolError("A one-off task must be in the future")
    return at.astimezone(BERLIN).isoformat()


async def find_task(tx: Tx, ctx: ToolCtx, ref: int | str) -> Row:
    if isinstance(ref, int) or str(ref).strip().isdigit():
        row = await tx.get(scheduled_tasks, int(ref))
        if row is None:
            raise ToolError(f"No task {ref}")
        return row
    rows = await tx.all(
        tx.select(scheduled_tasks, scheduled_tasks.c.name == str(ref).strip()).order_by(
            scheduled_tasks.c.enabled.desc(), scheduled_tasks.c.id
        )
    )
    mine = [r for r in rows if owns(ctx, r)]
    protected = [r for r in rows if r["protected"]]
    for group in (mine, protected):
        if group:
            return group[0]
    raise ToolError(f"No task named {ref!r} that this session may change")


@registry.register(
    "schedule_task",
    ScheduleTaskArgs,
    description=(
        "Schedule a wake-up or a check for this case or fault, such as 'check whether "
        "Sophie accepted' at the answer-by time. At most ten open tasks per case, no "
        "interval under five minutes. The task ends when the case closes."
    ),
    group="scheduling",
)
async def schedule_task(ctx: ToolCtx, tx: Tx, args: ScheduleTaskArgs) -> dict[str, Any]:
    now = ctx.now()
    case_id, fault_id = _subject(ctx)
    if args.handler not in AGENT_HANDLERS:
        raise ToolError(f"The agent may schedule only {', '.join(AGENT_HANDLERS)}")
    if args.handler == "agent_check" and not (args.instruction or "").strip():
        raise ToolError("agent_check needs an instruction")
    value = check_frequency(args.schedule_kind, args.schedule_value, now)
    col = scheduled_tasks.c.case_id if case_id is not None else scheduled_tasks.c.fault_id
    open_tasks = await tx.count(
        scheduled_tasks,
        col == (case_id if case_id is not None else fault_id),
        scheduled_tasks.c.enabled.is_(True),
    )
    if open_tasks >= MAX_OPEN_TASKS:
        raise ToolError(f"This {'case' if case_id else 'fault'} already has ten open tasks")
    note = (args.note or args.reason).strip()
    params: dict[str, Any] = {"case_id": case_id, "fault_id": fault_id}
    if args.handler == "wake_session":
        params |= {"session_id": ctx.session_id, "note": note}
    else:
        params |= {"instruction": (args.instruction or "").strip(), "note": note}
    first = next_run(args.schedule_kind, value, now)
    subject = f"case {case_id}" if case_id else f"fault {fault_id}"
    row = await tx.insert(
        scheduled_tasks,
        {
            "name": (args.name or f"{args.handler} for {subject}").strip()[:120],
            "handler": args.handler,
            "params": params,
            "schedule_kind": args.schedule_kind,
            "schedule_value": value,
            "next_run_at": first,
            "case_id": case_id,
            "fault_id": fault_id,
            "created_by": "agent",
            "protected": False,
            "enabled": True,
            "expires_at": None,
            "max_runs": args.max_runs,
            "reason": args.reason.strip(),
            "created_at": now,
        },
    )
    return {"task": describe(row), "scheduled": True}


@registry.register(
    "reschedule_next_run",
    RescheduleArgs,
    description=(
        "Move only the next run of a task; afterwards its normal schedule applies. On a "
        "protected check (such as lock_health) the next run may only come earlier, never "
        "later. Your own tasks may move to any future time."
    ),
    group="scheduling",
)
async def reschedule_next_run(ctx: ToolCtx, tx: Tx, args: RescheduleArgs) -> dict[str, Any]:
    now = ctx.now()
    task = await find_task(tx, ctx, args.task)
    at = parse_at(args.at, now)
    if not task["enabled"]:
        raise ToolError(f"Task {task['name']} is not enabled")
    if task["protected"]:
        current = effective(task)
        if at < now:
            raise ToolError("The next run cannot be in the past")
        if current is not None and at >= current:
            raise ToolError(
                f"{task['name']} is a protected check: its next run "
                f"({current.astimezone(BERLIN):%H:%M %d %b}) may only come earlier"
            )
    elif not owns(ctx, task):
        raise ToolError("Only this session's own tasks can be moved later or earlier")
    elif at <= now:
        raise ToolError("The next run must be in the future")
    row = await tx.set(
        scheduled_tasks, task["id"], override_next_run_at=at, override_reason=args.reason.strip()
    )
    assert row is not None
    return {"task": describe(row), "rescheduled": True}


@registry.register(
    "cancel_task",
    CancelArgs,
    description="Cancel one of this session's own tasks. Protected checks cannot be cancelled.",
    group="scheduling",
)
async def cancel_task(ctx: ToolCtx, tx: Tx, args: CancelArgs) -> dict[str, Any]:
    task = await find_task(tx, ctx, args.task)
    if task["protected"]:
        raise ToolError(f"{task['name']} is a protected check and cannot be cancelled")
    if not owns(ctx, task):
        raise ToolError("Only this session's own tasks can be cancelled")
    row = await tx.set(
        scheduled_tasks,
        task["id"],
        enabled=False,
        override_next_run_at=None,
        override_reason=None,
        reason=args.reason.strip(),
    )
    assert row is not None
    return {"task": describe(row), "cancelled": True}


async def open_tasks_for(tx: Tx, *, case_id: int | None = None, fault_id: int | None = None):
    """Enabled tasks of a case or fault, for the session's context."""
    where = []
    if case_id is not None:
        where.append(scheduled_tasks.c.case_id == case_id)
    if fault_id is not None:
        where.append(scheduled_tasks.c.fault_id == fault_id)
    if not where:
        return []
    return [
        describe(r)
        for r in await tx.all(
            tx.select(scheduled_tasks, sa.or_(*where), scheduled_tasks.c.enabled.is_(True))
        )
    ]
