"""Scheduled tasks (plan sections 21 and 24.11). Role ``admin``.

An admin may create, edit, enable or disable any task. ``PATCH`` changes the base
schedule for all future runs; ``POST /tasks/{id}/next-run`` moves only the next run.
"""

from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import AwareDatetime, BaseModel, Field

from app.api.deps import ApiError, get_services, jsonable, page, require_permission
from app.db.models import scheduled_tasks, task_runs
from app.db.session import Row, Tx
from app.identity.claims import ADMIN, Claims
from app.scheduler.loop import effective, next_run, validate_schedule
from app.services import Services

router = APIRouter(tags=["tasks"])

ServicesDep = Annotated[Services, Depends(get_services)]
AdminDep = Annotated[Claims, Depends(ADMIN)]


class TaskIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    handler: str
    params: dict[str, Any] = {}
    schedule_kind: Literal["interval", "cron", "once"] = "interval"
    schedule_value: str
    case_id: int | None = None
    fault_id: int | None = None
    expires_at: AwareDatetime | None = None
    max_runs: int | None = Field(default=None, ge=1)
    reason: str | None = None


class TaskPatch(BaseModel):
    params: dict[str, Any] | None = None
    schedule_value: str | None = None
    enabled: bool | None = None
    expires_at: AwareDatetime | None = None
    reason: str | None = None


class NextRunIn(BaseModel):
    at: AwareDatetime
    reason: str = Field(min_length=1)


def _handlers() -> dict[str, Any]:
    from app.scheduler.handlers import HANDLERS

    return HANDLERS


def _check_schedule(kind: str, value: str, now: datetime) -> datetime:
    try:
        validate_schedule(kind, value)
        first = next_run(kind, value, now)
    except ValueError as exc:
        raise ApiError(422, "invalid_schedule", str(exc)) from exc
    if first is None:
        raise ApiError(422, "invalid_schedule", "A one-off time must be in the future")
    return first


async def _last_runs(tx: Tx, task_ids: list[int]) -> dict[int, dict[str, Any]]:
    if not task_ids:
        return {}
    rows = await tx.all(
        tx.select(task_runs, task_runs.c.task_id.in_(task_ids))
        .distinct(task_runs.c.task_id)
        .order_by(task_runs.c.task_id, task_runs.c.ran_at.desc(), task_runs.c.id.desc())
    )
    return {r["task_id"]: _run(r) for r in rows}


def _run(r: Row) -> dict[str, Any]:
    return jsonable(
        {
            "id": r["id"],
            "planned_at": r["planned_at"],
            "ran_at": r["ran_at"],
            "outcome": r["outcome"],
            "events_emitted": r["events_emitted"],
            "detail": r["detail"],
        }
    )


def _task(t: Row, last_run: dict[str, Any] | None) -> dict[str, Any]:
    return jsonable(
        {
            "id": t["id"],
            "name": t["name"],
            "handler": t["handler"],
            "params": t["params"],
            "schedule_kind": t["schedule_kind"],
            "schedule_value": t["schedule_value"],
            "next_run_at": t["next_run_at"],
            "override_next_run_at": t["override_next_run_at"],
            "override_reason": t["override_reason"],
            "effective_next_run_at": effective(t) if t["enabled"] else None,
            "protected": t["protected"],
            "enabled": t["enabled"],
            "created_by": t["created_by"],
            "case_id": t["case_id"],
            "fault_id": t["fault_id"],
            "expires_at": t["expires_at"],
            "max_runs": t["max_runs"],
            "run_count": t["run_count"],
            "reason": t["reason"],
            "created_at": t["created_at"],
            "last_run": last_run,
        }
    )


async def _get(tx: Tx, task_id: int) -> Row:
    row = await tx.get(scheduled_tasks, task_id)
    if row is None:
        raise ApiError(404, "not_found", f"No task {task_id}")
    return row


async def _one(tx: Tx, task_id: int) -> dict[str, Any]:
    row = await _get(tx, task_id)
    return _task(row, (await _last_runs(tx, [task_id])).get(task_id))


@router.get("/tasks")
async def list_tasks(
    services: ServicesDep,
    _: AdminDep,
    case_id: int | None = None,
    created_by: str | None = None,
    enabled: bool | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: str | None = None,
) -> dict[str, Any]:
    where = []
    if case_id is not None:
        where.append(scheduled_tasks.c.case_id == case_id)
    if created_by:
        where.append(scheduled_tasks.c.created_by == created_by)
    if enabled is not None:
        where.append(scheduled_tasks.c.enabled.is_(enabled))
    async with services.db.tx() as tx:
        rows = await tx.all(tx.select(scheduled_tasks, *where).order_by(scheduled_tasks.c.id))
        last = await _last_runs(tx, [r["id"] for r in rows])
    return page([_task(r, last.get(r["id"])) for r in rows], limit, cursor)


@router.post("/tasks", status_code=201)
async def create_task(services: ServicesDep, claims: AdminDep, body: TaskIn) -> dict[str, Any]:
    if body.handler not in _handlers():
        raise ApiError(
            422,
            "unknown_handler",
            f"No handler {body.handler!r}",
            {"handlers": sorted(_handlers())},
        )
    now = services.now()
    first = _check_schedule(body.schedule_kind, body.schedule_value, now)
    await require_permission(
        services, claims, "task:edit", {"type": "task", "handler": body.handler}
    )
    async with services.db.tx() as tx:
        row = await tx.insert(
            scheduled_tasks,
            {
                "name": body.name,
                "handler": body.handler,
                "params": body.params,
                "schedule_kind": body.schedule_kind,
                "schedule_value": body.schedule_value,
                "next_run_at": first,
                "case_id": body.case_id,
                "fault_id": body.fault_id,
                "created_by": "admin",
                "protected": False,
                "enabled": True,
                "expires_at": body.expires_at,
                "max_runs": body.max_runs,
                "reason": body.reason or f"created by {claims.sub}",
                "created_at": now,
            },
        )
    services.bus.publish("task.updated", row["id"], f"{row['name']} created", now)
    return _task(row, None)


@router.patch("/tasks/{task_id}")
async def patch_task(
    services: ServicesDep, claims: AdminDep, task_id: int, body: TaskPatch
) -> dict[str, Any]:
    now = services.now()
    async with services.db.tx() as tx:
        task = await _get(tx, task_id)
        await require_permission(
            services,
            claims,
            "task:edit",
            {"type": "task", "id": task_id, "protected": task["protected"]},
        )
        values: dict[str, Any] = {}
        if body.params is not None:
            values["params"] = body.params
        if body.expires_at is not None:
            values["expires_at"] = body.expires_at
        if body.reason:
            values["reason"] = body.reason
        if body.schedule_value is not None and body.schedule_value != task["schedule_value"]:
            values["schedule_value"] = body.schedule_value
            values["next_run_at"] = _check_schedule(task["schedule_kind"], body.schedule_value, now)
        if body.enabled is not None:
            values["enabled"] = body.enabled
            if body.enabled and "next_run_at" not in values:
                nxt = task["next_run_at"]
                if nxt is None or nxt < now:
                    values["next_run_at"] = _check_schedule(
                        task["schedule_kind"], task["schedule_value"], now
                    )
        if values:
            await tx.set(scheduled_tasks, task_id, **values)
        out = await _one(tx, task_id)
    services.bus.publish("task.updated", task_id, f"{out['name']} changed", now)
    return out


@router.post("/tasks/{task_id}/next-run")
async def set_next_run(
    services: ServicesDep, claims: AdminDep, task_id: int, body: NextRunIn
) -> dict[str, Any]:
    now = services.now()
    async with services.db.tx() as tx:
        task = await _get(tx, task_id)
        await require_permission(services, claims, "task:edit", {"type": "task", "id": task_id})
        if not task["enabled"]:
            raise ApiError(409, "task_disabled", "Enable the task before moving its next run")
        await tx.set(
            scheduled_tasks,
            task_id,
            override_next_run_at=body.at,
            override_reason=f"{body.reason} (by {claims.sub})",
        )
        out = await _one(tx, task_id)
    services.bus.publish("task.updated", task_id, f"{out['name']} next run moved", now)
    return out


@router.delete("/tasks/{task_id}/next-run")
async def clear_next_run(services: ServicesDep, claims: AdminDep, task_id: int) -> dict[str, Any]:
    now = services.now()
    async with services.db.tx() as tx:
        await _get(tx, task_id)
        await require_permission(services, claims, "task:edit", {"type": "task", "id": task_id})
        await tx.set(scheduled_tasks, task_id, override_next_run_at=None, override_reason=None)
        out = await _one(tx, task_id)
    services.bus.publish("task.updated", task_id, f"{out['name']} override cleared", now)
    return out


@router.get("/tasks/{task_id}/runs")
async def list_runs(
    services: ServicesDep,
    _: AdminDep,
    task_id: int,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: str | None = None,
) -> dict[str, Any]:
    async with services.db.tx() as tx:
        await _get(tx, task_id)
        rows = await tx.all(
            tx.select(task_runs, task_runs.c.task_id == task_id).order_by(
                task_runs.c.ran_at.desc(), task_runs.c.id.desc()
            )
        )
    return page([_run(r) for r in rows], limit, cursor)
