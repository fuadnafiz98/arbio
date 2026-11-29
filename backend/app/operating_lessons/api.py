"""Operations endpoints for correction, review, approval and replay."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import func, select

from app.api.deps import ApiError, get_services, jsonable
from app.db.models import assignment_corrections, operating_lesson_runs, operating_lessons, tickets
from app.db.session import Row, Tx
from app.identity.claims import ADMIN, Claims
from app.operating_lessons import corrections, review, routing
from app.services import Services

router = APIRouter(tags=["operating lessons"])

Svc = Annotated[Services, Depends(get_services)]
Admin = Annotated[Claims, Depends(ADMIN)]
PathID = Annotated[int, Path(gt=0, lt=2**63)]
RecordID = Annotated[int, Field(strict=True, gt=0, lt=2**63)]


class CorrectionIn(BaseModel):
    owner_ref: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
    ]
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]
    scope: Literal["once", "property"] = "once"


class RejectIn(BaseModel):
    reason: (
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]
        | None
    ) = None


class ReplayIn(BaseModel):
    ticket_id: RecordID | None = None


def _assignment(ticket: Row, correction: Row | None, coverage: list[dict]) -> dict:
    record = corrections.routing_record(ticket)
    current = next((item for item in coverage if item["team"] == ticket["owner_ref"]), None)
    return jsonable(
        {
            "ticket_id": ticket["id"],
            "property_id": record["property_id"],
            "work_type": record["work_type"],
            "owner_ref": ticket["owner_ref"],
            "status": ticket["status"],
            "eligible_teams": coverage,
            "correction": correction,
            "decision": corrections.current_decision(ticket, correction, current),
        }
    )


@router.get("/tickets/{ticket_id}/assignment-correction")
async def get_assignment(ticket_id: PathID, services: Svc, _: Admin):
    async with services.db.tx() as tx:
        ticket, unit = await corrections.lock_ticket(tx, ticket_id)
        current = await corrections.latest(tx, ticket_id)
        teams = await routing.eligible_teams(
            tx, services, unit, corrections.routing_record(ticket)["work_type"]
        )
        return _assignment(ticket, current, teams)


@router.post("/tickets/{ticket_id}/assignment-correction")
async def correct_assignment(ticket_id: PathID, body: CorrectionIn, services: Svc, claims: Admin):
    async with services.db.activity(), services.db.tx() as tx:
        ticket, unit = await corrections.lock_ticket(tx, ticket_id, for_update=True)
        updated, correction = await corrections.correct(
            tx, services, claims, ticket, unit, **body.model_dump()
        )
        teams = await routing.eligible_teams(
            tx, services, unit, corrections.routing_record(ticket)["work_type"]
        )
        return _assignment(updated, correction, teams)


@router.get("/operations/lessons")
async def list_lessons(services: Svc, _: Admin):
    async with services.db.tx() as tx:
        items = await tx.all(
            tx.select(operating_lessons).order_by(operating_lessons.c.id.desc()).limit(100)
        )
        run = await tx.first(
            tx.select(operating_lesson_runs).order_by(operating_lesson_runs.c.id.desc()).limit(1)
        )
        return jsonable(
            {
                "items": [
                    {
                        **row,
                        "blocked_reason": await review.source_problem(tx, row)
                        if row["status"] in ("approved", "pending")
                        else None,
                    }
                    for row in items
                ],
                "latest_run": run,
            }
        )


@router.post("/operations/lessons/review")
async def review_lessons(services: Svc, claims: Admin):
    await corrections.authorize(services, claims, "operating_lesson:review", {})
    run, items = await review.run_review(services, trigger="manual", actor_sub=claims.sub)
    return jsonable({"run": run, "items": items})


async def _lesson(tx: Tx, lesson_id: int) -> Row:
    lesson = await tx.get(operating_lessons, lesson_id)
    if lesson is None:
        raise ApiError(404, "not_found", "No such operating lesson")
    return lesson


@router.post("/operations/lessons/{lesson_id}/approve")
async def approve_lesson(lesson_id: PathID, services: Svc, claims: Admin):
    async with services.db.activity(), services.db.tx() as tx:
        lesson = await _lesson(tx, lesson_id)
        await corrections.authorize(
            services,
            claims,
            "operating_lesson:approve",
            {
                key: lesson[key]
                for key in ("property_id", "work_type", "owner_ref", "source_ticket_id")
            },
        )
        scope = f"lesson:{tx.org}:{lesson['property_id']}:{lesson['work_type']}"
        await tx.execute(select(func.pg_advisory_xact_lock(func.hashtextextended(scope, 0))))
        lesson = await tx.one(
            tx.select(operating_lessons, operating_lessons.c.id == lesson_id).with_for_update()
        )
        if lesson["status"] not in ("pending", "approved"):
            raise ApiError(409, "lesson_not_approvable", "Only a pending lesson can be approved")
        if reason := await review.source_problem(tx, lesson, lock_source=True):
            raise ApiError(409, "lesson_not_approvable", reason)
        if lesson["status"] == "approved":
            return jsonable(lesson)
        await tx.execute(
            tx.update(
                operating_lessons,
                operating_lessons.c.property_id == lesson["property_id"],
                operating_lessons.c.work_type == lesson["work_type"],
                operating_lessons.c.status == "approved",
            ).values(status="superseded")
        )
        approved = await tx.set(
            operating_lessons,
            lesson_id,
            status="approved",
            approved_at=services.now(),
            approved_by=claims.sub,
        )
    return jsonable(approved)


@router.post("/operations/lessons/{lesson_id}/reject")
async def reject_lesson(
    lesson_id: PathID, services: Svc, claims: Admin, body: RejectIn | None = None
):
    async with services.db.activity(), services.db.tx() as tx:
        lesson = await _lesson(tx, lesson_id)
        await corrections.authorize(
            services,
            claims,
            "operating_lesson:approve",
            {
                key: lesson[key]
                for key in ("property_id", "work_type", "owner_ref", "source_ticket_id")
            },
        )
        lesson = await tx.one(
            tx.select(operating_lessons, operating_lessons.c.id == lesson_id).with_for_update()
        )
        if lesson["status"] == "rejected":
            return jsonable(lesson)
        if lesson["status"] != "pending":
            raise ApiError(409, "lesson_not_rejectable", "Only a pending lesson can be rejected")
        source = await tx.get(tickets, lesson["source_ticket_id"])
        reason, _ = services.redactor.scrub(
            body.reason if body else None, corrections.ticket_scope(source, lesson["property_id"])
        )
        rejected = await tx.set(
            operating_lessons,
            lesson_id,
            status="rejected",
            rejection_reason=reason,
            rejected_at=services.now(),
            rejected_by=claims.sub,
        )
        return jsonable(rejected)


@router.post("/operations/lessons/{lesson_id}/replay")
async def replay_lesson(lesson_id: PathID, services: Svc, _: Admin, body: ReplayIn | None = None):
    async with services.db.tx() as tx:
        lesson = await _lesson(tx, lesson_id)
        ticket_id = (
            body.ticket_id if body and body.ticket_id is not None else lesson["source_ticket_id"]
        )
        ticket, unit = await corrections.lock_ticket(tx, ticket_id)
        correction = await tx.get(assignment_corrections, lesson["correction_id"])
        before = (
            correction["before"] if ticket_id == lesson["source_ticket_id"] else routing.baseline()
        )
        problem = await review.source_problem(tx, lesson)
        return jsonable(
            await review.replay(services, lesson, ticket, unit, before, blocked_reason=problem)
        )
