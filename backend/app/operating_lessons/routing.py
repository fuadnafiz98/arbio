"""Route work from the confirmed property, work type, and current coverage."""

from typing import Any

from sqlalchemy import String, any_, cast, func
from sqlalchemy.dialects.postgresql import ARRAY

from app.db.models import cases, operating_lessons, people, tickets, units
from app.db.session import Row, Tx
from app.operating_lessons.identity import is_coordination_key, report_subject_signatures
from app.ports.permission import PermissionUnavailable

LOCK_REVIEW = "lock_work_review"
WORK_REVIEW = "work_assignment_review"
REVIEW_KINDS = {LOCK_REVIEW, WORK_REVIEW}
INTERIOR_LOCK = "interior_lock"
EXTERIOR_LOCK = "exterior_lock"
UNKNOWN_LOCK = "unknown_lock"
LOCK_WORK = {INTERIOR_LOCK, EXTERIOR_LOCK, UNKNOWN_LOCK}
LOCK_LABELS = {
    INTERIOR_LOCK: "interior lock",
    EXTERIOR_LOCK: "exterior lock",
    UNKNOWN_LOCK: "lock location",
}
TRIAGE_TEAM = "central_ops"


def is_learnable_work(work_type: object) -> bool:
    return work_type == INTERIOR_LOCK or is_coordination_key(work_type)


async def property_work_keys(tx: Tx, property_id: str, report: str) -> frozenset[str] | None:
    subjects = report_subject_signatures(report)
    if not subjects:
        return frozenset()
    subject = func.replace(func.split_part(operating_lessons.c.work_type, ":", 3), "-", "")
    keys = await tx.scalars(
        tx.select_cols(operating_lessons, operating_lessons.c.work_type)
        .where(
            operating_lessons.c.property_id == property_id,
            operating_lessons.c.status.in_(("pending", "approved")),
            operating_lessons.c.work_type.startswith("work:"),
            subject == any_(cast(sorted(subjects), ARRAY(String))),
        )
        .distinct()
        .order_by(operating_lessons.c.work_type)
        .limit(51)
    )
    return frozenset(key for key in keys if is_coordination_key(key)) if len(keys) <= 50 else None


def baseline(work_type: str | None = None) -> dict:
    return {
        "team": TRIAGE_TEAM,
        "status": "on_hold",
        "reason": (
            "A lead must confirm local coverage for this lock work."
            if work_type is None or work_type in LOCK_WORK
            else "A lead must confirm which team covers this work."
        ),
        "lesson_id": None,
        "source_ticket_id": None,
        "coverage": None,
    }


def matches(lesson: Row, unit: Row | None, work_type: str) -> bool:
    return bool(
        unit
        and unit["property_id"] == lesson["property_id"]
        and work_type == lesson["work_type"]
        and is_learnable_work(work_type)
    )


async def coverage(services: Any, unit: Row, work_type: str, team: str) -> dict:
    resource = {
        "team": team,
        "unit_id": unit["resource_id"],
        "property_id": unit["property_id"],
        "city": unit["city"],
        "work_type": work_type,
        "work_family": "coordination" if is_coordination_key(work_type) else "lock",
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
    decision = baseline(work_type)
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
    tx: Tx,
    services: Any,
    unit_id: str | None,
    work_type: str,
    case_id: int | None,
    *,
    allow_lesson: bool = False,
) -> dict:
    from app.operating_lessons.confidence import assess
    from app.operating_lessons.review import source_problem

    unit = await tx.get(units, unit_id) if unit_id else None
    property_id = unit["property_id"] if unit else None
    lesson = None
    if property_id and (work_type in LOCK_WORK or allow_lesson) and is_learnable_work(work_type):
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
        support = None
        problem = await source_problem(tx, lesson, lock_source=decision["status"] == "open")
        if not problem and decision["status"] == "open":
            target = await tx.get(cases, case_id) if case_id else None
            support = await assess(
                tx,
                services.settings,
                lesson,
                now=services.now(),
                exclude_case=case_id,
                exclude_stay=target["reservation_id"] if target else None,
                lock_evidence=True,
            )
            problem = support.blocked_reason or support.approval_problem(lesson)
        if problem:
            decision = await evaluate(services, unit, work_type, lesson, blocked_reason=problem)
        if support is not None:
            decision["confidence"] = support.public()
    return {"property_id": property_id, "work_type": work_type, "initial": decision}


async def open_handover(
    tx: Tx, services: Any, case: Row, need: Row, *, classified_by: str | None = None
) -> tuple[Row, bool]:
    from app.tickets.service import create, transition

    identity = need["assignment_identity"]
    work_type = identity["work_type"] if identity else need["hypothesis"]
    lock_work = identity is None
    kind = LOCK_REVIEW if lock_work else WORK_REVIEW
    goal = "lock-review" if lock_work else "assignment-review"
    goal_key = f"{goal}:need:{need['id']}"
    existing = await tx.first(
        tx.select(tickets, tickets.c.goal_key == goal_key, tickets.c.status != "cancelled")
        .order_by(tickets.c.id.desc())
        .limit(1)
    )
    if existing is not None:
        return existing, False
    route = await new_route(
        tx,
        services,
        case["unit_id"],
        work_type,
        case["id"],
        allow_lesson=bool(not classified_by and identity and identity.get("matched") is True),
    )
    if identity:
        route.update(
            subject=identity["subject"],
            intent=identity["intent"],
            source_excerpt=identity["source_excerpt"],
        )
    decision = route["initial"]
    title = (
        f"Review {LOCK_LABELS[work_type]} work"
        if lock_work
        else f"Review {identity['subject']} report"
    )
    body = (
        "Confirm safe access and the work required. This handover does not authorize "
        "entry, a vendor visit or a repair."
        if lock_work
        else "Review the guest's report and record the team's response. Entry, vendor "
        "visits and repairs require separate authorization."
    )
    if classified_by:
        fallback = await tx.first(
            tx.select(
                tickets,
                tickets.c.need_id == need["id"],
                tickets.c.case_id == case["id"],
                tickets.c.goal_key == f"handover:need:{need['id']}",
                tickets.c.kind.is_(None),
                tickets.c.type == "handover",
                tickets.c.owner_type == "team",
                tickets.c.status.in_(("open", "on_hold")),
                tickets.c.accepted_at.is_(None),
                tickets.c.planned_at.is_(None),
            ).with_for_update()
        )
        if fallback and not fallback["proof"]:
            route["initial"] = {
                **decision,
                "team": fallback["owner_ref"],
                "status": fallback["status"],
                "reason": "The lead confirmed the work type on this existing assignment.",
            }
            ticket = await transition(
                tx,
                services,
                fallback,
                fallback["status"],
                by=classified_by,
                kind=kind,
                title=title,
                proof_type="staff_note",
                goal_key=goal_key,
                brief={**(fallback["brief"] or {}), "body": body, "assignment_route": route},
            )
            return ticket, True
    return await create(
        tx,
        services,
        type="handover",
        kind=kind,
        title=title,
        owner_type="team",
        owner_ref=decision["team"],
        case_id=case["id"],
        need_id=need["id"],
        unit_id=case["unit_id"],
        reservation_id=case["reservation_id"],
        brief={"body": body, "assignment_route": route},
        goal_key=goal_key,
        due_at=services.now(),
        proof_type="staff_note",
        status=decision["status"],
    )
