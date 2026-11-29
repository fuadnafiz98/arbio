"""Resolve lock work from the confirmed property, work type, and current coverage."""

from typing import Any

from app.db.models import operating_lessons, people, units
from app.db.session import Row, Tx
from app.ports.permission import PermissionUnavailable

LOCK_REVIEW = "lock_work_review"
INTERIOR_LOCK = "interior_lock"
EXTERIOR_LOCK = "exterior_lock"
UNKNOWN_LOCK = "unknown_lock"
LOCK_WORK = {INTERIOR_LOCK, EXTERIOR_LOCK, UNKNOWN_LOCK}
TRIAGE_TEAM = "central_ops"


def baseline() -> dict:
    return {
        "team": TRIAGE_TEAM,
        "status": "on_hold",
        "reason": "A lead must confirm local coverage for this lock work.",
        "lesson_id": None,
        "source_ticket_id": None,
        "coverage": None,
    }


def matches(lesson: Row, unit: Row | None, work_type: str) -> bool:
    return bool(
        unit
        and unit["property_id"] == lesson["property_id"]
        and work_type == lesson["work_type"] == INTERIOR_LOCK
    )


async def coverage(services: Any, unit: Row, work_type: str, team: str) -> dict:
    resource = {
        "team": team,
        "unit_id": unit["resource_id"],
        "property_id": unit["property_id"],
        "city": unit["city"],
        "work_type": work_type,
    }
    try:
        answer = await services.permission.check(
            {"type": "agent"}, "assignment:coverage", resource, {}
        )
        eligible = answer.decision in ("allow", "notify")
        people, next_at = await services.permission.on_shift(team) if eligible else ([], None)
    except PermissionUnavailable:
        eligible, people, next_at = False, [], None
    return {
        "team": team,
        "eligible": eligible,
        "on_shift": [person.model_dump() for person in people],
        "next_available_at": next_at,
    }


async def eligible_teams(tx: Tx, services: Any, unit: Row, work_type: str) -> list[dict]:
    from app.scheduler.handlers.vendor_coverage import pm_team

    directory = await tx.scalars(
        tx.select_cols(people, people.c.team)
        .where(people.c.type == "Employee", people.c.team.is_not(None))
        .distinct()
    )
    teams = sorted(set(directory) | {pm_team(unit["city"])})
    result = []
    for team in teams:
        current = await coverage(services, unit, work_type, team)
        if current["eligible"]:
            result.append(current)
    return result


async def evaluate(
    services: Any,
    unit: Row | None,
    work_type: str,
    lesson: Row | None,
    *,
    recorded_coverage: dict | None = None,
    blocked_reason: str | None = None,
) -> dict:
    decision = baseline()
    if lesson is None or not matches(lesson, unit, work_type):
        return decision
    decision.update(lesson_id=lesson["id"], source_ticket_id=lesson["source_ticket_id"])
    if blocked_reason:
        decision["reason"] = blocked_reason
        return decision
    current = (
        recorded_coverage
        if recorded_coverage is not None
        else await coverage(services, unit, work_type, lesson["owner_ref"])
    )
    decision["coverage"] = current
    if not current["eligible"]:
        decision["reason"] = "Coverage for the approved team could not be verified."
    elif not current["on_shift"]:
        decision["reason"] = "The approved team has no one on shift for this work."
    else:
        decision.update(
            team=lesson["owner_ref"], status="open", reason="Approved lesson with current coverage."
        )
    return decision


async def new_route(
    tx: Tx, services: Any, unit_id: str | None, work_type: str, case_id: int | None
) -> dict:
    from app.operating_lessons.review import source_problem

    unit = await tx.get(units, unit_id) if unit_id else None
    property_id = unit["property_id"] if unit else None
    lesson = None
    if property_id and work_type == INTERIOR_LOCK:
        lesson = await tx.first(
            tx.select(
                operating_lessons,
                operating_lessons.c.property_id == property_id,
                operating_lessons.c.work_type == work_type,
                operating_lessons.c.status == "approved",
            )
        )
        if lesson is not None and lesson["source_case_id"] == case_id:
            lesson = None
    decision = await evaluate(services, unit, work_type, lesson)
    if lesson is not None:
        problem = await source_problem(tx, lesson, lock_source=decision["status"] == "open")
        if problem:
            decision = await evaluate(services, unit, work_type, lesson, blocked_reason=problem)
    return {"property_id": property_id, "work_type": work_type, "initial": decision}
