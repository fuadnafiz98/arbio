"""The scheduler's tick (plan section 21).

On every clock tick it runs each enabled task where
``coalesce(override_next_run_at, next_run_at) <= now``. After a run it clears the
override and computes ``next_run_at`` from the base schedule, so an override moves only
the next run. Handlers only emit events; they never act directly.
"""

import logging
import re
from datetime import datetime, timedelta
from typing import Any

import sqlalchemy as sa

from app.db.models import scheduled_tasks, task_runs
from app.timeutil import DEFAULT_ZONE as BERLIN

log = logging.getLogger(__name__)

_DURATION = re.compile(r"^(\d+)\s*(s|m|h|d)$")


def parse_duration(value: str) -> timedelta:
    m = _DURATION.match(value.strip())
    if not m:
        raise ValueError(f"Not a duration: {value!r} (use 15m, 2h, 1d)")
    n, unit = int(m.group(1)), m.group(2)
    return timedelta(**{{"s": "seconds", "m": "minutes", "h": "hours", "d": "days"}[unit]: n})


def _cron_field(spec: str, lo: int, hi: int) -> set[int]:
    out: set[int] = set()
    for part in spec.split(","):
        step = 1
        if "/" in part:
            part, step_s = part.split("/")
            step = int(step_s)
        if part == "*":
            a, b = lo, hi
        elif "-" in part:
            a_s, b_s = part.split("-")
            a, b = int(a_s), int(b_s)
        else:
            a = b = int(part)
        out.update(range(a, b + 1, step))
    return out


def cron_next(expr: str, after: datetime, tz_name: str | None = None) -> datetime:
    """Next UTC instant after ``after`` matching a 5-field cron expression in ``tz_name`` (DST-safe)."""
    from app.timeutil import UTC, zone

    tz = zone(tz_name)
    fields = expr.split()
    if len(fields) != 5:
        raise ValueError("cron needs 5 fields")
    minutes = _cron_field(fields[0], 0, 59)
    hours = _cron_field(fields[1], 0, 23)
    days = _cron_field(fields[2], 1, 31)
    months = _cron_field(fields[3], 1, 12)
    weekdays = {d % 7 for d in _cron_field(fields[4], 0, 7)}  # 0 and 7 are Sunday
    # Step in wall-clock minutes so a "12:00 every day" schedule stays at 12:00 local time across DST.
    local_start = after.astimezone(tz).replace(second=0, microsecond=0) + timedelta(minutes=1)
    naive = local_start.replace(tzinfo=None)
    for _ in range(366 * 24 * 60):
        if (
            naive.minute in minutes
            and naive.hour in hours
            and naive.day in days
            and naive.month in months
            and (naive.isoweekday() % 7) in weekdays
        ):
            candidate = naive.replace(tzinfo=tz).astimezone(UTC)
            if candidate > after:
                return candidate
        naive += timedelta(minutes=1)
    raise ValueError("cron expression never matches")


def next_run(kind: str, value: str, after: datetime, tz_name: str | None = None) -> datetime | None:
    if kind == "interval":
        return after + parse_duration(value)
    if kind == "cron":
        return cron_next(value, after, tz_name=tz_name)
    if kind == "once":
        from app.timeutil import to_utc

        at = to_utc(datetime.fromisoformat(value), tz_name)
        return at if at > after else None
    raise ValueError(f"Unknown schedule kind {kind}")


def validate_schedule(kind: str, value: str, tz_name: str | None = None) -> None:
    if kind == "interval":
        parse_duration(value)
    elif kind == "cron":
        cron_next(value, datetime(2026, 1, 1, tzinfo=BERLIN), tz_name=tz_name)
    elif kind == "once":
        datetime.fromisoformat(value)
    else:
        raise ValueError(f"Unknown schedule kind {kind}")


def effective(task: Any) -> datetime | None:
    return task["override_next_run_at"] or task["next_run_at"]


async def due_tasks(services: Any) -> list[Any]:
    now = services.now()
    async with services.db.tx() as tx:
        return await tx.all(
            tx.select(
                scheduled_tasks,
                scheduled_tasks.c.enabled.is_(True),
                sa.func.coalesce(
                    scheduled_tasks.c.override_next_run_at, scheduled_tasks.c.next_run_at
                )
                <= now,
            ).order_by(
                sa.func.coalesce(
                    scheduled_tasks.c.override_next_run_at, scheduled_tasks.c.next_run_at
                ),
                scheduled_tasks.c.id,
            )
        )


async def run_task(services: Any, task: Any) -> dict[str, Any]:
    from app.scheduler.handlers import HANDLERS

    now = services.now()
    planned = effective(task)
    handler = HANDLERS.get(task["handler"])
    outcome = "ok"
    emitted = 0
    findings = 0
    detail: dict[str, Any] = {}
    if task["expires_at"] and task["expires_at"] <= now:
        outcome = "expired"
    elif handler is None:
        outcome = "unknown_handler"
    else:
        try:
            result = await handler(services, task)
            emitted = result.get("events", 0)
            findings = result.get("findings", 0)
            detail = result
            outcome = "found" if findings else "nothing"
        except Exception as exc:  # a broken check must not stop the loop
            log.exception("Task %s failed", task["name"])
            outcome = f"error:{type(exc).__name__}"
    async with services.db.tx() as tx:
        run_count = task["run_count"] + 1
        nxt = None
        if outcome != "expired":
            base = task["next_run_at"]
            if task["override_next_run_at"] and base and base > now:
                # The override ran; the base schedule is untouched (section 21).
                nxt = base
            else:
                nxt = next_run(
                    task["schedule_kind"],
                    task["schedule_value"],
                    now,
                    tz_name=task.get("schedule_tz")
                    if hasattr(task, "get")
                    else task["schedule_tz"],
                )
        done = (
            outcome == "expired"
            or (task["max_runs"] is not None and run_count >= task["max_runs"])
            or (task["schedule_kind"] == "once")
            or nxt is None
        )
        await tx.set(
            scheduled_tasks,
            task["id"],
            run_count=run_count,
            next_run_at=nxt,
            override_next_run_at=None,
            override_reason=None,
            enabled=not done,
        )
        await tx.insert(
            task_runs,
            {
                "task_id": task["id"],
                "planned_at": planned,
                "ran_at": now,
                "outcome": outcome,
                "events_emitted": emitted,
                "detail": {k: v for k, v in detail.items() if k not in ("events", "findings")},
            },
        )
    services.analytics.log(
        "task_runs_log",
        {
            "task_id": task["id"],
            "ran_at": now,
            "handler": task["handler"],
            "outcome": outcome,
            "events_emitted": emitted,
            "findings": findings,
        },
    )
    services.bus.publish("task.ran", task["id"], f"{task['name']}: {outcome}", now)
    return {"task": task["name"], "outcome": outcome, "events": emitted, "findings": findings}


async def tick(services: Any) -> list[dict[str, Any]]:
    """Run every due task once and refresh ranks for open cases on each clock tick (section 7)."""
    ran = []
    for task in await due_tasks(services):
        ran.append(await run_task(services, task))
    try:
        from app.db.models import OPEN_TICKET_STATUSES, cases, faults, tickets
        from app.ranking.score import rank_linked, rank_ticket

        async with services.db.tx() as tx:
            open_cases = await tx.all(tx.select(cases, cases.c.status == "open"))
            for c in open_cases:
                await rank_linked(tx, services, case_id=c["id"])
            open_faults = await tx.all(tx.select(faults, faults.c.status == "open"))
            for f in open_faults:
                await rank_linked(tx, services, fault_id=f["id"])
            unlinked_tickets = await tx.all(
                tx.select(
                    tickets,
                    tickets.c.status.in_(OPEN_TICKET_STATUSES),
                    tickets.c.case_id.is_(None),
                    tickets.c.fault_id.is_(None),
                )
            )
            for t in unlinked_tickets:
                await rank_ticket(tx, services, t["id"])
    except Exception:
        log.exception("Rank refresh on tick failed")
    return ran
