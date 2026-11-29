"""Commit model-selected calendars and handle operational changes."""

import json
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any

import sqlalchemy as sa
from pydantic import BaseModel, Field
from sqlalchemy.dialects.postgresql import Range, insert

from app.db.models import (
    planning_checkouts,
    planning_runs,
    planning_work,
    reservations,
    tickets,
    units,
)
from app.db.session import Row, Tx, retry_deadlock
from app.events.envelope import internal
from app.events.queue import enqueue
from app.events.stream import Audience
from app.llm.types import ModelOutput, ModelUnavailable, Prompt, Turn
from app.planning import demand
from app.planning.calendar import Assignment, Calendar, Choice, dependencies, viable_plans
from app.ports.permission import PermissionUnavailable
from app.tickets import service as ticket_service
from app.timeutil import local_date

REASONS = {
    "assigned": "The slot fits the trade, working hours, booking window and shared calendar.",
    "commitment_kept": "The existing assignment fits the current schedule.",
    "in_progress": "The assigned person has started the work.",
    "in_progress_affected": "The person has started. Operations must confirm a safe handover.",
    "awaiting_proof": "Completion has been reported. The required proof is pending.",
    "waiting_on_dependency": "An earlier job needs a feasible slot or proof before this work can start.",
    "window_too_short": "The work no longer fits in the remaining window.",
    "qualified_coverage_missing": "No available provider covers the trade, skills and location.",
    "shift_unavailable": "Qualified staff have no working period long enough in this window.",
    "vacancy_unavailable": "The flat has no sufficiently long vacant period in this window.",
    "capacity_or_travel": "Existing assignments and travel leave no feasible slot.",
    "building_approval_required": "This building-system job needs the team responsible for that system.",
    "repair_approval_required": "The written repair quote still needs approval.",
    "on_hold": "The ticket is on hold.",
    "job_blocked": "The owner has recorded a blocker on the ticket.",
    "waiting_for_parts": "A required part has no confirmed delivery date.",
    "missing_trade": "The ticket needs a trade before it can be assigned.",
    "declined": "The assigned person declined. A replacement is being planned.",
}


class PlanDecision(BaseModel):
    option_id: str
    reason: str = Field(min_length=1, max_length=1200)


class PlanningError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


async def lock_calendar(tx: Tx) -> None:
    """Calendar writers share an organisation lock. Provider calls run outside it."""
    await tx.execute(
        sa.select(
            sa.func.pg_advisory_xact_lock(sa.func.hashtextextended(f"operations-plan:{tx.org}", 0))
        )
    )


def publish_change(services: Any, unit_ids: list[str]) -> None:
    services.bus.publish(
        "planning.updated",
        None,
        "Operations assignment changed",
        services.now(),
        Audience(),
        unit_ids=unit_ids,
    )


async def request_replan(
    tx: Tx,
    services: Any,
    unit_ids: list[str],
    trigger: str,
    *,
    key: str,
) -> bool:
    scope = sorted(set(unit_ids))
    ev = internal(
        "planning_replan",
        services.now(),
        {"unit_ids": scope, "trigger": trigger},
        dedupe=f"planning:{key}",
        queue="background",
    )
    _, duplicate = await enqueue(tx, services, ev)
    return not duplicate


async def record_checkout(tx: Tx, services: Any, stay: Row, event: Row) -> bool:
    inserted = await tx.scalar(
        insert(planning_checkouts)
        .values(
            organisation_id=tx.org,
            reservation_id=stay["resource_id"],
            unit_id=stay["unit_id"],
            event_id=event["id"],
            confirmed_at=event["at"],
        )
        .on_conflict_do_nothing()
        .returning(planning_checkouts.c.reservation_id)
    )
    if inserted is None:
        return False
    await request_replan(
        tx, services, [stay["unit_id"]], "checkout_confirmed", key=f"checkout:{inserted}"
    )
    return True


async def calendar_change(
    tx: Tx,
    services: Any,
    vendor_id: int,
    trigger: str,
    *,
    worker_id: int | None = None,
    period: tuple[datetime, datetime] | None = None,
    key: str,
) -> None:
    calendar = await Calendar.read(tx, services.now())
    touched = set()
    for work in calendar.work.values():
        job = calendar.tickets[work["ticket_id"]]
        assignment = calendar.assignment(job)
        if not assignment or assignment.vendor_id != vendor_id:
            continue
        if worker_id is not None and assignment.worker_id not in (None, worker_id):
            continue
        if period and not (assignment.start < period[1] and period[0] < assignment.end):
            continue
        touched.add(work["unit_id"])
    if touched:
        await request_replan(tx, services, sorted(touched), trigger, key=key)


async def decline(
    tx: Tx,
    services: Any,
    job: Row,
    work: Row,
    *,
    by: str,
    reason: str,
    worker_id: int | None,
) -> Row:
    if work["started_at"]:
        raise PlanningError("already_started", "Ask Operations to hand over work already started")
    vendor_id = int(job["owner_ref"])
    worker_declines = set(work["declined_worker_ids"])
    vendor_declines = set(job["excluded_vendor_ids"])
    if worker_id is None:
        vendor_declines.add(vendor_id)
    else:
        worker_declines.add(worker_id)
    row = await ticket_service.transition(
        tx,
        services,
        job,
        "open",
        by=by,
        owner_type="team",
        owner_ref="central_ops",
        worker_id=None,
        planned_at=None,
        accepted_at=None,
        accepted_by=None,
        excluded_vendor_ids=sorted(vendor_declines),
    )
    await tx.set(
        planning_work,
        job["id"],
        declined_worker_ids=sorted(worker_declines),
        person_key=None,
        reserved_period=None,
        reason_code="declined",
        reason=REASONS["declined"],
        updated_at=services.now(),
    )
    updated = await ticket_service.add_update(
        tx,
        job["id"],
        by=by,
        kind="change",
        body={
            "outcome": "declined",
            "reason": reason,
            "vendor_id": vendor_id,
            "worker_id": worker_id,
        },
        at=services.now(),
    )
    await request_replan(
        tx, services, [job["unit_id"]], "assignment_declined", key=f"decline:{updated['id']}"
    )
    await ticket_service.notify_sessions(tx, services, row, "declined", by=by)
    return row


async def ensure_start(tx: Tx, services: Any, job: Row, work: Row) -> Assignment:
    from app.tickets import decisions

    now = services.now()
    if not decisions.repair_authorized(job):
        raise PlanningError("quote_required", "The repair quote needs approval before work")
    if job["status"] != "accepted":
        raise PlanningError("assignment_not_accepted", "Accept this assignment before starting")
    calendar = await Calendar.read(tx, now)
    assignment = calendar.assignment(job)
    if not assignment:
        raise PlanningError("assignment_changed", "Wait for a confirmed person and visit time")
    if calendar.occupied(
        work, now, now + timedelta(minutes=work["duration_minutes"]), forecast=False
    ):
        raise PlanningError("vacancy_unconfirmed", "Wait for confirmed vacancy before entering")
    if any(
        calendar.tickets.get(dep_id, {}).get("status") != "proven" for dep_id in job["depends_on"]
    ):
        raise PlanningError(
            "dependency_unproven", "The preceding work still needs its required proof"
        )
    if now < assignment.start:
        raise PlanningError("too_early", "Wait for the assigned start time")
    end = now + timedelta(minutes=work["duration_minutes"])
    if end > work["window_end"]:
        raise PlanningError("window_too_short", "The work no longer fits before the deadline")
    actual = Assignment(
        job["id"], job["unit_id"], assignment.vendor_id, assignment.worker_id, now, end
    )
    scheduled = [
        slot for other in calendar.tickets.values() if (slot := calendar.assignment(other))
    ]
    if not calendar.existing_valid(work, job, actual, now, scheduled):
        raise PlanningError(
            "assignment_changed", "The slot changed. Operations must replan this work"
        )
    return actual


async def finish(tx: Tx, services: Any, job: Row, work: Row) -> None:
    await tx.set(
        planning_work, job["id"], person_key=None, reserved_period=None, updated_at=services.now()
    )
    if job["status"] == "proven":
        await request_replan(
            tx,
            services,
            [work["unit_id"]],
            "proof_received",
            key=f"proof:{job['id']}:{job['updated_at'].isoformat()}",
        )


async def move_turnover(
    tx: Tx,
    services: Any,
    job: Row,
    work: Row,
    planned_at: datetime,
    checkout_time: str | None,
    *,
    by: str,
    reason: str,
) -> Row:
    """Move an approved turnover under the caller's calendar lock."""
    now = services.now()
    calendar = await Calendar.read(tx, now)
    current = calendar.assignment(job)
    departure_id = work["departure_reservation_id"]
    departure = next(
        (stay for stay in calendar.stays[work["unit_id"]] if stay["resource_id"] == departure_id),
        None,
    )
    if (
        work["kind"] != "turnover"
        or work["started_at"]
        or job["status"] not in ("offered", "accepted")
        or demand.source_block(job)
        or not current
        or not departure
        or departure["lifecycle_state"] not in demand.OCCUPIED
        or calendar.confirmation(work["unit_id"], departure_id)
    ):
        raise PlanningError("assignment_changed", "This departure clean can no longer be moved")

    revised_departure = {**departure, "check_out_time": checkout_time}
    timezone = calendar.timezone[work["unit_id"]]
    if local_date(planned_at, timezone) != departure["departure_date"]:
        raise PlanningError("assignment_changed", "The approved time is outside the checkout date")
    window_start = demand.at(revised_departure, "departure", timezone)
    revised_work = {**work, "window_start": window_start}
    calendar.stays[work["unit_id"]] = [
        revised_departure if stay["resource_id"] == departure_id else stay
        for stay in calendar.stays[work["unit_id"]]
    ]
    revised = replace(
        current, start=planned_at, end=planned_at + timedelta(minutes=work["duration_minutes"])
    )
    period = Range(revised.start, revised.end, bounds="[)")
    preceding_end = dependencies(calendar, job, {})
    scheduled = [
        slot for other in calendar.tickets.values() if (slot := calendar.assignment(other))
    ]
    if (
        preceding_end is None
        or not calendar.existing_valid(
            revised_work, job, revised, max(now, preceding_end), scheduled
        )
        or await tx.first(
            tx.select(
                planning_work,
                planning_work.c.ticket_id != job["id"],
                planning_work.c.reserved_period.overlaps(period),
                sa.or_(
                    planning_work.c.unit_id == work["unit_id"],
                    planning_work.c.person_key == revised.person_key,
                ),
            )
        )
    ):
        raise PlanningError(
            "assignment_changed",
            "The approved time conflicts with the current work or booking calendar",
        )

    await tx.set(reservations, departure_id, check_out_time=checkout_time)
    row = await ticket_service.transition(
        tx,
        services,
        job,
        job["status"],
        by=by,
        planned_at=planned_at,
        due_at=planned_at,
        offer_count=job["offer_count"] + 1,
        answer_by=planned_at if job["status"] == "offered" else job["answer_by"],
    )
    await tx.set(
        planning_work,
        job["id"],
        window_start=window_start,
        person_key=revised.person_key,
        reserved_period=period,
        updated_at=now,
    )
    update = await ticket_service.add_update(
        tx,
        job["id"],
        by=by,
        kind="change",
        body={"planned_at": planned_at.isoformat(), "reason": reason},
        at=now,
    )
    await request_replan(
        tx,
        services,
        [work["unit_id"]],
        "checkout_window_changed",
        key=f"turnover-move:{update['id']}",
    )
    return row


def _changed(calendar: Calendar, tid: int, choice: Choice) -> bool:
    existing = calendar.assignment(calendar.tickets[tid])
    return choice.assignment != existing


def _model_context(calendar: Calendar, plans: list[dict[int, Choice]]) -> dict:
    jobs = {}
    options = []
    for index, plan in enumerate(plans, 1):
        options.append(
            {
                "option_id": str(index),
                "assignments": [_proposal(calendar, tid, choice) for tid, choice in plan.items()],
            }
        )
        for tid in plan:
            if tid in jobs:
                continue
            item = calendar.work[tid]
            job = calendar.tickets[tid]
            place = calendar.places[item["unit_id"]]
            jobs[tid] = {
                "ticket_id": tid,
                "kind": item["kind"],
                "trade": job["trade"],
                "skills": job["skills"],
                "unit": place.unit_name,
                "city": place.city,
                "status": job["status"],
                "days_open": max(0, (calendar.now - job["created_at"]).days),
                "window_start": item["window_start"].isoformat(),
                "window_end": item["window_end"].isoformat(),
                "duration_minutes": item["duration_minutes"],
                "proof_type": job["proof_type"],
                "depends_on": job["depends_on"],
                "vacancy_confirmed": not calendar.occupied(
                    item,
                    calendar.now,
                    calendar.now + timedelta(minutes=item["duration_minutes"]),
                    forecast=False,
                ),
            }
    return {"work": list(jobs.values()), "options": options}


def _proposal(calendar: Calendar, tid: int, choice: Choice) -> dict:
    assignment = choice.assignment
    result = {"ticket_id": tid, "disposition": choice.reason_code}
    if assignment:
        vendor = calendar.vendors.get(assignment.vendor_id)
        worker = calendar.workers.get(assignment.worker_id)
        result.update(
            existing=not _changed(calendar, tid, choice),
            vendor=vendor["name"] if vendor else None,
            worker=worker["name"] if worker else None,
            start=assignment.start.isoformat(),
            end=assignment.end.isoformat(),
            travel_buffer_minutes=choice.travel_minutes,
            other_booked_minutes=choice.booked_minutes,
        )
    return result


async def _decide(services: Any, evidence: dict, trigger: str) -> ModelOutput:
    async def offline() -> ModelOutput:
        return ModelOutput(
            None,
            [],
            "offline-policy",
            0,
            data=PlanDecision(
                option_id="1",
                reason="The earliest feasible calendar keeps valid commitments and covers the most deadline-bound work.",
            ),
        )

    return await services.llm.ask(
        1,
        Prompt(
            "You assign field work for an apartment operator. Choose one whole feasible calendar by its option_id. Keep valid commitments, protect the next arrival, and prefer shorter travel and lower workload. Explain the actual trade-off or blocker in one or two sentences using only these records. Scheduled departure is not proof of vacancy, and an assigned predecessor is not proof of completion. Never add assignments or invent capacity.",
            [Turn("user", json.dumps({"trigger": trigger, **evidence}, ensure_ascii=False))],
        ),
        schema=PlanDecision,
        offline=offline if services.settings.offline_policy else None,
        purpose="operations_plan",
        use_cache=False,
    )


async def _write_plan(
    tx: Tx,
    services: Any,
    calendar: Calendar,
    plan: dict[int, Choice],
    model: str,
    *,
    by: str = "operations planner",
) -> None:
    changing = {tid for tid, choice in plan.items() if _changed(calendar, tid, choice)}
    for tid in sorted(changing):
        await tx.set(planning_work, tid, person_key=None, reserved_period=None)
    for tid, choice in plan.items():
        work = calendar.work[tid]
        job = calendar.tickets[tid]
        reason_code = choice.reason_code
        if work["started_at"] and choice.assignment:
            assignment = choice.assignment
            unavailable = [
                *calendar.time_off.get((assignment.vendor_id, None), []),
                *calendar.time_off.get((assignment.vendor_id, assignment.worker_id), []),
            ]
            if any(assignment.start < hi and lo < assignment.end for lo, hi in unavailable):
                reason_code = "in_progress_affected"
        reason = REASONS[reason_code]
        if tid not in changing:
            values = {}
            if (
                reason_code == "commitment_kept"
                and choice.assignment
                and not work["reserved_period"]
            ):
                slot = choice.assignment
                values.update(
                    person_key=slot.person_key,
                    reserved_period=Range(slot.start, slot.end, bounds="[)"),
                )
            if reason_code != work["reason_code"] and not (
                reason_code == "commitment_kept" and work["reason_code"] == "assigned"
            ):
                values.update(reason_code=reason_code, reason=reason, model=work["model"] or model)
            if values:
                await tx.set(planning_work, tid, updated_at=calendar.now, **values)
            continue

        slot = choice.assignment
        if slot:
            updates = {
                "owner_type": "vendor",
                "owner_ref": str(slot.vendor_id),
                "worker_id": slot.worker_id,
                "planned_at": slot.start,
                "vendor_reason": reason,
                "answer_by": slot.start,
                "proof_type": job["proof_type"] or "staff_note",
                "offer_count": job["offer_count"] + 1,
                "seen_by_owner_at": None,
            }
            if job["status"] == "accepted":
                job = await ticket_service.transition(tx, services, job, "open", by=by)
            row = await ticket_service.transition(
                tx,
                services,
                job,
                "offered",
                by=by,
                accepted_at=None,
                accepted_by=None,
                **updates,
            )
            period = Range(slot.start, slot.end, bounds="[)")
            await tx.set(
                planning_work,
                tid,
                person_key=slot.person_key,
                reserved_period=period,
                reason_code=reason_code,
                reason=reason,
                model=model,
                updated_at=calendar.now,
            )
            action = "assignment_offered"
        else:
            row = await ticket_service.transition(
                tx,
                services,
                job,
                "open",
                by=by,
                owner_type="team",
                owner_ref="central_ops",
                worker_id=None,
                planned_at=None,
                accepted_at=None,
                accepted_by=None,
                answer_by=None,
            )
            await tx.set(
                planning_work,
                tid,
                reason_code=reason_code,
                reason=reason,
                model=model,
                updated_at=calendar.now,
            )
            action = "assignment_released"
        await ticket_service.add_update(
            tx,
            tid,
            by=by,
            kind="change",
            body={
                "outcome": action,
                "reason_code": reason_code,
                "model": model,
                "worker_id": row["worker_id"],
                "previous_worker_id": calendar.tickets[tid]["worker_id"],
                "start": row["planned_at"].isoformat() if row["planned_at"] else None,
            },
            at=calendar.now,
        )
        previous = calendar.assignment(calendar.tickets[tid])
        if previous and (not slot or slot.person_key != previous.person_key):
            previous_vendor = previous.vendor_id
            previous_workers = (previous.worker_id,) if previous.worker_id else ()
            tx.after_commit(
                lambda ticket_id=tid, vendor_id=previous_vendor, worker_ids=previous_workers: (
                    services.bus.publish(
                        "ticket.cancelled",
                        ticket_id,
                        "Assignment transferred",
                        services.now(),
                        Audience(admin=False, vendor_ids=(vendor_id,), worker_ids=worker_ids),
                    )
                )
            )


async def write_confirmed_assignments(
    tx: Tx, services: Any, calendar: Calendar, plan: dict[int, Choice], *, actor_sub: str
) -> None:
    """Save a reviewed subset of offers under the caller's calendar lock."""
    await _write_plan(tx, services, calendar, plan, "operator copilot", by=actor_sub)


async def _existing_run(tx: Tx, key: str | None) -> Row | None:
    return (
        await tx.first(tx.select(planning_runs, planning_runs.c.request_key == key))
        if key
        else None
    )


def _arrival_blockers(
    calendar: Calendar, plan: dict[int, Choice]
) -> dict[tuple[str, str], list[int]]:
    blockers: dict[tuple[str, str], list[int]] = {}
    for ticket_id, choice in plan.items():
        work = calendar.work[ticket_id]
        arrival = work["arrival_reservation_id"]
        if arrival and not choice.assignment and choice.reason_code != "awaiting_proof":
            blockers.setdefault((work["unit_id"], arrival), []).append(ticket_id)
    return blockers


async def _coverage_handovers(
    tx: Tx,
    services: Any,
    calendar: Calendar,
    scope: list[str],
    plan: dict[int, Choice],
    lead_name: str | None,
) -> None:
    blockers = _arrival_blockers(calendar, plan)
    previous = await tx.all(
        tx.select(
            tickets,
            tickets.c.kind == "planning_capacity",
            tickets.c.source == "operations_plan",
            tickets.c.unit_id.in_(scope),
            tickets.c.status != "cancelled",
        ).order_by(tickets.c.id)
    )
    by_arrival = {(row["unit_id"], row["reservation_id"]): row for row in previous}
    for key, ticket in by_arrival.items():
        if key not in blockers and ticket_service.is_open(ticket):
            await ticket_service.transition(
                tx, services, ticket, "cancelled", by="operations planner"
            )

    for (unit_id, arrival), ticket_ids in blockers.items():
        blocked = [
            {
                "ticket_id": ticket_id,
                "title": calendar.tickets[ticket_id]["title"],
                "reason": REASONS[plan[ticket_id].reason_code],
                "duration_minutes": calendar.work[ticket_id]["duration_minutes"],
            }
            for ticket_id in ticket_ids
        ]
        deadline = min(calendar.work[ticket_id]["window_end"] for ticket_id in ticket_ids)
        place = calendar.places[unit_id]
        ticket = by_arrival.get((unit_id, arrival))
        existing_brief = (ticket["brief"] or {}) if ticket else {}
        if (
            ticket
            and existing_brief.get("blockers") == blocked
            and existing_brief.get("work_deadline") == deadline.isoformat()
        ):
            continue
        due_at = (
            min(calendar.now, ticket["due_at"]) if ticket and ticket["due_at"] else calendar.now
        )
        title = f"Review arrival coverage: {place.unit_name}"
        if lead_name:
            title += f" ({lead_name})"
        brief = {
            "body": (
                "Check the blocked jobs and confirm qualified cover or a revised arrival window. "
                "Update the confirmed facts, replan this flat and record the outcome here."
            ),
            "lead_name": ticket["accepted_by"] if ticket and ticket["accepted_by"] else lead_name,
            "blockers": blocked,
            "work_deadline": deadline.isoformat(),
        }
        if ticket and ticket_service.is_open(ticket):
            await ticket_service.transition(
                tx,
                services,
                ticket,
                ticket["status"],
                by="operations planner",
                brief=brief,
                due_at=due_at,
            )
            continue
        await ticket_service.create(
            tx,
            services,
            type="handover",
            kind="planning_capacity",
            title=title,
            owner_type="team",
            owner_ref="central_ops",
            unit_id=unit_id,
            reservation_id=arrival,
            brief=brief,
            due_at=due_at,
            proof_type="staff_note",
            goal_key=f"operations-plan:capacity:{unit_id}:{arrival}",
            source="operations_plan",
        )


async def _audit(
    tx: Tx,
    services: Any,
    unit_ids: list[str],
    trigger: str,
    request_key: str | None,
    *,
    model: str | None,
    status: str,
    summary: str,
) -> Row:
    row = await tx.insert(
        planning_runs,
        {
            "unit_ids": unit_ids,
            "trigger": trigger,
            "request_key": request_key,
            "model": model,
            "status": status,
            "summary": summary,
            "created_at": services.now(),
        },
    )
    tx.after_commit(
        lambda: services.bus.publish(
            "planning.updated",
            row["id"],
            summary,
            services.now(),
            Audience(),
            unit_ids=unit_ids,
            status=status,
        )
    )
    return row


async def run(
    services: Any,
    *,
    unit_ids: list[str],
    trigger: str,
    request_key: str | None = None,
) -> Row:
    async def plan_and_commit() -> Row:
        return await _run(services, unit_ids=unit_ids, trigger=trigger, request_key=request_key)

    return await retry_deadlock(plan_and_commit)


async def _run(
    services: Any,
    *,
    unit_ids: list[str],
    trigger: str,
    request_key: str | None = None,
) -> Row:
    scope = sorted(set(unit_ids))
    for _ in range(3):
        async with services.db.tx() as tx:
            await lock_calendar(tx)
            if saved := await _existing_run(tx, request_key):
                return saved
            actual_scope = scope or sorted(
                await tx.scalars(tx.select_cols(units, units.c.resource_id))
            )
            planned_at = services.now()
            await demand.reconcile(tx, services, actual_scope, planned_at)
            calendar = await Calendar.read(tx, planned_at)
            plans = viable_plans(calendar, actual_scope)
            if not plans[0]:
                await _coverage_handovers(tx, services, calendar, actual_scope, {}, None)
                return await _audit(
                    tx,
                    services,
                    actual_scope,
                    trigger,
                    request_key,
                    model=None,
                    status="no_change",
                    summary="No open planning work in this scope.",
                )
            if trigger == "calendar_sweep" and not any(
                _changed(calendar, tid, choice)
                or (
                    calendar.work[tid]["reason_code"] != choice.reason_code
                    and not (
                        choice.reason_code == "commitment_kept"
                        and calendar.work[tid]["reason_code"] == "assigned"
                    )
                )
                for tid, choice in plans[0].items()
            ):
                return await _audit(
                    tx,
                    services,
                    actual_scope,
                    trigger,
                    request_key,
                    model=None,
                    status="no_change",
                    summary="The current assignments still fit the calendar.",
                )
            evidence = _model_context(calendar, plans)

        try:
            output = await _decide(services, evidence, trigger)
        except ModelUnavailable:
            output = None
        choice = output.data if output and isinstance(output.data, PlanDecision) else None
        option = next(
            (index for index in range(len(plans)) if choice and choice.option_id == str(index + 1)),
            None,
        )
        lead_name = None
        if option is not None and _arrival_blockers(calendar, plans[option]):
            try:
                on_shift, _ = await services.permission.on_shift("central_ops")
                lead_name = on_shift[0].name if on_shift else None
            except PermissionUnavailable:
                pass

        async with services.db.tx() as tx:
            await lock_calendar(tx)
            if saved := await _existing_run(tx, request_key):
                return saved
            # Refresh demand from current records with the original planning time, so the
            # passing seconds alone do not change windows anchored to this run.
            await demand.reconcile(tx, services, actual_scope, planned_at)
            latest = await Calendar.read(tx, services.now())
            current_plans = viable_plans(latest, actual_scope)
            current = _model_context(latest, current_plans)
            if evidence != current:
                continue
            if option is None:
                return await _audit(
                    tx,
                    services,
                    actual_scope,
                    trigger,
                    request_key,
                    model=output.model if output else None,
                    status="needs_review",
                    summary=(
                        "The model did not return a feasible calendar choice."
                        if output
                        else "The planning model was unavailable. Review the calendar and retry."
                    ),
                )
            assert output and choice
            selected = current_plans[option]
            await _write_plan(tx, services, latest, selected, output.model)
            await _coverage_handovers(tx, services, latest, actual_scope, selected, lead_name)
            clean_reason, _ = services.redactor.scrub(choice.reason)
            return await _audit(
                tx,
                services,
                actual_scope,
                trigger,
                request_key,
                model=output.model,
                status="applied",
                summary=(clean_reason or choice.reason)[:1200],
            )
    async with services.db.tx() as tx:
        await lock_calendar(tx)
        if saved := await _existing_run(tx, request_key):
            return saved
        return await _audit(
            tx,
            services,
            actual_scope,
            trigger,
            request_key,
            model=None,
            status="needs_review",
            summary="The shared calendar changed during each review. Try this scope again.",
        )
