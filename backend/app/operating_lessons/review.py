"""Build review candidates from the latest correction, acceptance and completion."""

from typing import Any, Literal

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert

from app.db.models import (
    assignment_corrections,
    needs,
    operating_lesson_runs,
    operating_lessons,
    ticket_updates,
    tickets,
    units,
)
from app.db.session import Row, Tx
from app.operating_lessons.corrections import latest, routing_record
from app.operating_lessons.routing import (
    LOCK_REVIEW,
    REVIEW_KINDS,
    evaluate,
    is_learnable_work,
    matches,
)
from app.tickets.proof import satisfies
from app.timeutil import format_utc


def completion_evidence(correction: Row, ticket: Row | None) -> dict | None:
    if (
        ticket is None
        or ticket["kind"] not in REVIEW_KINDS
        or correction["scope"] != "property"
        or not is_learnable_work(correction["work_type"])
        or ticket["status"] != "proven"
        or ticket["owner_type"] != "team"
        or ticket["owner_ref"] != correction["owner_ref"]
        or ticket["accepted_at"] is None
        or ticket["accepted_at"] < correction["assigned_at"]
        or not ticket["accepted_by"]
        or not ticket["proof_type"]
        or routing_record(ticket).get("property_id") != correction["property_id"]
        or routing_record(ticket).get("work_type") != correction["work_type"]
    ):
        return None
    for item in ticket["proof"]:
        if satisfies(ticket["proof_type"], item):
            return {
                "accepted_by": ticket["accepted_by"],
                "accepted_at": format_utc(ticket["accepted_at"]),
                "proved_at": format_utc(ticket["updated_at"]),
                "proof_kind": item["kind"],
            }
    return None


def _latest_correction_ids(tx: Tx):
    return tx.select_cols(
        assignment_corrections, sa.func.max(assignment_corrections.c.id)
    ).group_by(assignment_corrections.c.ticket_id)


async def _proof_reopened(tx: Tx, correction: Row) -> bool:
    return bool(
        await tx.first(
            tx.select(
                ticket_updates,
                ticket_updates.c.ticket_id == correction["ticket_id"],
                ticket_updates.c.kind.in_(("lock_work_reopened", "assignment_work_reopened")),
                ticket_updates.c.body["correction_id"].astext == str(correction["id"]),
            )
        )
    )


async def source_problem(tx: Tx, lesson: Row, *, lock_source: bool = False) -> str | None:
    query = tx.select(tickets, tickets.c.id == lesson["source_ticket_id"])
    ticket = await tx.first(query.with_for_update(read=True) if lock_source else query)
    correction = await latest(tx, lesson["source_ticket_id"])
    if (
        not correction
        or correction["id"] != lesson["correction_id"]
        or completion_evidence(correction, ticket) is None
    ):
        return "The source assignment no longer has matching completion proof."
    if await _proof_reopened(tx, correction):
        return "The source was reopened after completion."
    unit = await tx.get(units, ticket["unit_id"])
    if not unit or unit["property_id"] != lesson["property_id"]:
        return "The source ticket no longer belongs to this property."
    prior = assignment_corrections.c
    override = await tx.first(
        tx.select_cols(assignment_corrections, prior.id)
        .where(
            prior.property_id == lesson["property_id"],
            prior.work_type == lesson["work_type"],
            prior.scope == "property",
            prior.before["lesson_id"].astext == str(lesson["id"]),
            prior.before["status"].astext != "on_hold",
            prior.before["team"].astext == lesson["owner_ref"],
            prior.owner_ref != lesson["owner_ref"],
        )
        .limit(1)
    )
    if override:
        return "A lead corrected this automatic assignment to a different team for this property."
    newer = await tx.all(
        tx.select(
            assignment_corrections,
            assignment_corrections.c.id.in_(_latest_correction_ids(tx)),
            assignment_corrections.c.id > lesson["correction_id"],
            assignment_corrections.c.property_id == lesson["property_id"],
            assignment_corrections.c.work_type == lesson["work_type"],
            assignment_corrections.c.scope == "property",
            assignment_corrections.c.owner_ref != lesson["owner_ref"],
        )
    )
    for other in newer:
        other_ticket = await tx.get(tickets, other["ticket_id"])
        if completion_evidence(other, other_ticket) is None or await _proof_reopened(tx, other):
            continue
        other_unit = await tx.get(units, other_ticket["unit_id"])
        if other_unit and other_unit["property_id"] == lesson["property_id"]:
            return "A newer completed correction points to a different team for this work."
    return None


async def reopen_source(tx: Tx, services: Any, need: Row, event: Row) -> bool:
    from app.tickets.service import add_update, transition

    ticket = await tx.first(
        tx.select(
            tickets,
            tickets.c.need_id == need["id"],
            tickets.c.kind.in_(REVIEW_KINDS),
            tickets.c.status == "proven",
        )
        .order_by(tickets.c.id.desc())
        .with_for_update()
    )
    if ticket is None:
        return False
    correction = await latest(tx, ticket["id"])
    await transition(tx, services, ticket, "accepted", by="guest feedback", proof=[], result=None)
    await add_update(
        tx,
        ticket["id"],
        by="guest feedback",
        kind="lock_work_reopened" if ticket["kind"] == LOCK_REVIEW else "assignment_work_reopened",
        at=services.now(),
        body={"correction_id": correction["id"] if correction else None, "event_id": event["id"]},
    )
    return True


async def replay(
    services: Any,
    lesson: Row,
    ticket: Row,
    unit: Row | None,
    before: dict,
    *,
    recorded_coverage: dict | None = None,
    as_of: str | None = None,
    blocked_reason: str | None = None,
) -> dict:
    work_type = routing_record(ticket)["work_type"]
    return {
        "lesson_id": lesson["id"],
        "ticket_id": ticket["id"],
        "as_of": as_of or format_utc(services.now()),
        "before": before,
        "after": await evaluate(
            services,
            unit,
            work_type,
            lesson,
            recorded_coverage=recorded_coverage,
            blocked_reason=blocked_reason,
        ),
        "matched": matches(lesson, unit, work_type),
    }


async def _source_replay(tx: Tx, services: Any, lesson: Row, ticket: Row, correction: Row) -> dict:
    unit = await tx.get(units, ticket["unit_id"])
    update = await tx.first(
        tx.select(
            ticket_updates,
            ticket_updates.c.ticket_id == ticket["id"],
            ticket_updates.c.kind == "assignment_corrected",
            ticket_updates.c.body["correction_id"].astext == str(correction["id"]),
        )
    )
    historical = update["body"].get("coverage") if update else None
    return await replay(
        services,
        lesson,
        ticket,
        unit,
        correction["before"],
        recorded_coverage=historical,
        as_of=format_utc(correction["assigned_at"]) if historical else None,
    )


async def run_review(
    services: Any, *, trigger: Literal["nightly", "manual"], actor_sub: str
) -> tuple[Row, list[Row]]:
    async with services.db.activity(), services.db.tx() as tx:
        run = await tx.insert(
            operating_lesson_runs,
            {"trigger": trigger, "actor_sub": actor_sub, "created_at": services.now()},
        )
        reviewed = tx.select_cols(operating_lessons, operating_lessons.c.correction_id)
        corrections = await tx.all(
            tx.select(
                assignment_corrections,
                assignment_corrections.c.id.in_(_latest_correction_ids(tx)),
                assignment_corrections.c.scope == "property",
                assignment_corrections.c.id.not_in(reviewed),
            ).order_by(assignment_corrections.c.id)
        )
        items = []
        for correction in corrections:
            ticket = await tx.first(
                tx.select(tickets, tickets.c.id == correction["ticket_id"]).with_for_update()
            )
            evidence = completion_evidence(correction, ticket)
            if evidence is None:
                continue
            unit = await tx.get(units, ticket["unit_id"])
            if not unit or unit["property_id"] != correction["property_id"]:
                continue
            current = await latest(tx, ticket["id"])
            if (
                current is None
                or current["id"] != correction["id"]
                or await _proof_reopened(tx, correction)
            ):
                continue
            need = await tx.get(needs, ticket["need_id"]) if ticket["need_id"] else None
            row = await tx.first(
                insert(operating_lessons)
                .values(
                    organisation_id=tx.org,
                    review_run_id=run["id"],
                    correction_id=correction["id"],
                    source_ticket_id=ticket["id"],
                    source_case_id=ticket["case_id"],
                    source_event_id=need["source_event_id"] if need else None,
                    property_id=correction["property_id"],
                    work_type=correction["work_type"],
                    owner_ref=correction["owner_ref"],
                    reason=correction["reason"],
                    evidence=evidence,
                    created_at=services.now(),
                )
                .on_conflict_do_nothing(constraint="uq_operating_lesson_correction")
                .returning(operating_lessons)
            )
            if row is not None:
                source_replay = await _source_replay(tx, services, row, ticket, correction)
                items.append(await tx.set(operating_lessons, row["id"], replay=source_replay))
        run = await tx.set(operating_lesson_runs, run["id"], candidates=len(items))
        return run, items


async def run_scheduled(services: Any, task: Row) -> dict[str, int]:
    run, items = await run_review(services, trigger="nightly", actor_sub=f"scheduler:{task['id']}")
    return {"events": 0, "findings": 0, "review_id": run["id"], "candidates": len(items)}
