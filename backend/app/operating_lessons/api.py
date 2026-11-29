"""Operations endpoints for correction, review, approval and replay."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import func, select

from app.api.deps import ApiError, get_services, jsonable
from app.cases.service import try_close
from app.db.models import (
    assignment_corrections,
    cases,
    events,
    feedback,
    needs,
    operating_lesson_runs,
    operating_lessons,
    reservations,
    tickets,
    units,
)
from app.db.session import Row, Tx
from app.identity.claims import ADMIN, Claims
from app.operating_lessons import confidence, corrections, review, routing
from app.operating_lessons.identity import (
    CLASSIFICATION_REQUIRED,
    AssignmentEvidence,
    AssignmentProposal,
    ground_assignment,
)
from app.planning.service import publish_change
from app.services import Services
from app.tickets.service import add_update, transition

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


class ClassifyIn(AssignmentEvidence):
    need_id: RecordID


class DismissClassificationIn(BaseModel):
    need_id: RecordID
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]


async def _case_need(tx: Tx, case_id: int, need_id: int) -> tuple[Row, Row, Row]:
    case = await tx.get(cases, case_id)
    need = await tx.first(
        tx.select(needs, needs.c.id == need_id, needs.c.case_id == case_id).with_for_update()
    )
    if not case or not need:
        raise ApiError(404, "not_found", "No such guest need in this case")
    unit = await tx.get(units, case["unit_id"]) if case["unit_id"] else None
    if not unit or not unit["property_id"]:
        raise ApiError(409, "property_unknown", "The case has no confirmed property")
    return case, need, unit


async def _authorize_classification(
    services: Services, claims: Claims, case: Row, need: Row, unit: Row
) -> None:
    await corrections.authorize(
        services,
        claims,
        "assignment:correct",
        {
            "property_id": unit["property_id"],
            "unit_id": unit["resource_id"],
            "city": unit["city"],
            "case_id": case["id"],
            "need_id": need["id"],
            "scope": "once",
        },
    )


@router.get("/operations/unclassified-reports")
async def unclassified_reports(services: Svc, _: Admin):
    async with services.db.tx() as tx:
        reports = await tx.all(
            tx.select_cols(
                needs,
                needs.c.case_id,
                needs.c.id.label("need_id"),
                needs.c.summary,
                reservations.c.guest_name,
            )
            .select_from(
                needs.join(cases, cases.c.id == needs.c.case_id).outerjoin(
                    reservations,
                    (reservations.c.resource_id == cases.c.reservation_id)
                    & (reservations.c.organisation_id == cases.c.organisation_id),
                )
            )
            .where(needs.c.status == CLASSIFICATION_REQUIRED, cases.c.status == "open")
            .order_by(needs.c.created_at.desc(), needs.c.id.desc())
            .limit(100)
        )
    return jsonable({"items": reports})


@router.post("/cases/{case_id}/assignment-classification")
async def classify_assignment(case_id: PathID, body: ClassifyIn, services: Svc, claims: Admin):
    async with services.db.activity(), services.db.tx() as tx:
        case, need, unit = await _case_need(tx, case_id, body.need_id)
        source = await tx.get(events, need["source_event_id"]) if need["source_event_id"] else None
        if not corrections.eligible_assignment_source(case, unit, need, source):
            raise ApiError(
                409, "work_unconfirmed", "This need has no eligible guest report to classify"
            )
        await _authorize_classification(services, claims, case, need, unit)
        proposal = AssignmentProposal(**body.model_dump(exclude={"need_id"}))
        identity = ground_assignment(proposal, source["text"], frozenset())
        if not identity:
            raise ApiError(
                422,
                "evidence_unconfirmed",
                "Use the original sentence and its exact subject and problem text",
            )
        existing = need["assignment_identity"]
        previous_identity = None
        if existing and existing["work_type"] != identity["work_type"]:
            ticket = await tx.first(
                tx.select(
                    tickets, tickets.c.need_id == need["id"], tickets.c.kind == routing.WORK_REVIEW
                )
                .order_by(tickets.c.id.desc())
                .limit(1)
                .with_for_update()
            )
            if (
                not ticket
                or not corrections.can_reclassify_handover(ticket)
                or corrections.routing_record(ticket).get("property_id") != unit["property_id"]
                or await corrections.latest(tx, ticket["id"])
            ):
                raise ApiError(
                    409,
                    "work_already_classified",
                    "Only an unassigned held handover can change work identity",
                )
            previous_identity = existing["work_type"]
            need = await tx.set(needs, need["id"], assignment_identity=identity)
            route = {
                **corrections.routing_record(ticket),
                **{
                    key: identity[key]
                    for key in ("work_type", "subject", "intent", "source_excerpt")
                },
                "initial": routing.baseline(str(identity["work_type"])),
            }
            ticket = await transition(
                tx,
                services,
                ticket,
                "on_hold",
                by=claims.sub,
                title=f"Review {identity['subject']} report",
                brief={**ticket["brief"], "assignment_route": route},
            )
            created = True
        else:
            if existing is None:
                if need["status"] == CLASSIFICATION_REQUIRED:
                    tx.after_commit(lambda: publish_change(services, [unit["resource_id"]]))
                need = await tx.set(
                    needs,
                    need["id"],
                    assignment_identity=identity,
                    status="open",
                    waiting_on=None,
                )
            ticket, created = await routing.open_handover(
                tx, services, case, need, classified_by=claims.sub
            )
        if created:
            await add_update(
                tx,
                ticket["id"],
                by=claims.sub,
                kind="assignment_classified",
                at=services.now(),
                body={
                    "previous_work_type": previous_identity,
                    "work_type": identity["work_type"],
                    "source_event_id": source["id"],
                },
            )
        current = await corrections.latest(tx, ticket["id"])
        return jsonable(await corrections.assignment_view(tx, services, ticket, unit, current))


@router.post("/cases/{case_id}/assignment-classification/dismiss")
async def dismiss_classification(
    case_id: PathID, body: DismissClassificationIn, services: Svc, claims: Admin
):
    async with services.db.activity(), services.db.tx() as tx:
        case, need, unit = await _case_need(tx, case_id, body.need_id)
        await _authorize_classification(services, claims, case, need, unit)
        if need["assignment_identity"] or need["status"] not in (
            CLASSIFICATION_REQUIRED,
            "dismissed",
        ):
            raise ApiError(
                409,
                "work_not_awaiting_classification",
                "Only an unclassified report can be dismissed",
            )
        if need["status"] == CLASSIFICATION_REQUIRED:
            now = services.now()
            reason, _ = services.redactor.scrub(
                body.reason, corrections.ticket_scope(case, unit["property_id"])
            )
            await tx.set(needs, need["id"], status="dismissed", waiting_on=None, closed_at=now)
            await tx.insert(
                feedback,
                {
                    "case_id": case_id,
                    "from_type": "admin",
                    "from_sub": claims.sub,
                    "reason": "assignment_classification_dismissed",
                    "note": reason,
                    "effects": [
                        {"kind": "assignment_classification_dismissed", "need_id": need["id"]}
                    ],
                    "at": now,
                },
            )
            if case["status"] == "open":
                await try_close(tx, services, case_id)
            tx.after_commit(lambda: publish_change(services, [unit["resource_id"]]))
    return {"case_id": case_id, "need_id": body.need_id, "status": "dismissed"}


@router.get("/tickets/{ticket_id}/assignment-correction")
async def get_assignment(ticket_id: PathID, services: Svc, _: Admin):
    async with services.db.tx() as tx:
        ticket, unit = await corrections.work_ticket(tx, ticket_id)
        current = await corrections.latest(tx, ticket_id)
        return jsonable(await corrections.assignment_view(tx, services, ticket, unit, current))


@router.post("/tickets/{ticket_id}/assignment-correction")
async def correct_assignment(ticket_id: PathID, body: CorrectionIn, services: Svc, claims: Admin):
    async with services.db.activity(), services.db.tx() as tx:
        ticket, unit = await corrections.work_ticket(tx, ticket_id, for_update=True)
        updated, correction = await corrections.correct(
            tx, services, claims, ticket, unit, **body.model_dump()
        )
        return jsonable(await corrections.assignment_view(tx, services, updated, unit, correction))


@router.get("/operations/lessons")
async def list_lessons(services: Svc, _: Admin):
    async with services.db.tx() as tx:
        items = await tx.all(
            tx.select(operating_lessons).order_by(operating_lessons.c.id.desc()).limit(100)
        )
        run = await tx.first(
            tx.select(operating_lesson_runs).order_by(operating_lesson_runs.c.id.desc()).limit(1)
        )
        items_view = []
        by_route = {}
        for row in items:
            key = row["property_id"], row["work_type"], row["owner_ref"]
            if key not in by_route:
                by_route[key] = await confidence.assess(
                    tx, services.settings, row, now=services.now()
                )
            support = by_route[key]
            problem = None
            if row["status"] in ("approved", "pending"):
                problem = await review.source_problem(tx, row) or support.blocked_reason
            needs_approval = support.approval_problem(row)
            items_view.append(
                {
                    **row,
                    "confidence": support.public(),
                    "can_renew_approval": bool(needs_approval and not problem),
                    "blocked_reason": problem or needs_approval,
                }
            )
        return jsonable({"items": items_view, "latest_run": run})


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
        support = await confidence.assess(
            tx, services.settings, lesson, now=services.now(), lock_evidence=True
        )
        if support.blocked_reason:
            raise ApiError(409, "insufficient_evidence", support.blocked_reason)
        if lesson["status"] == "approved" and not support.approval_problem(lesson):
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
            evidence={**lesson["evidence"], "approval_confidence": support.public()},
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
        ticket, unit = await corrections.work_ticket(tx, ticket_id)
        correction = await tx.get(assignment_corrections, lesson["correction_id"])
        before = (
            correction["before"]
            if ticket_id == lesson["source_ticket_id"]
            else routing.baseline(corrections.routing_record(ticket)["work_type"])
        )
        source_preview = ticket_id == lesson["source_ticket_id"]
        support = await confidence.assess(
            tx,
            services.settings,
            lesson,
            now=services.now(),
            exclude_case=None if source_preview else ticket["case_id"],
            exclude_stay=None if source_preview else ticket["reservation_id"],
        )
        problem = (
            await review.source_problem(tx, lesson)
            or support.blocked_reason
            or support.approval_problem(lesson)
        )
        return jsonable(
            await review.replay(services, lesson, ticket, unit, before, blocked_reason=problem)
        )
