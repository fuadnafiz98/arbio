"""Propose and commit a confirmed subset of work through the Operations calendar."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.api.deps import ApiError, jsonable
from app.db.models import planning_work
from app.db.session import Row, Tx
from app.identity.claims import Claims
from app.ingest.redact import Scope
from app.operating_lessons.routing import LOCK_REVIEW
from app.operator_copilot.scope import private_text, upcoming_stay
from app.planning import demand
from app.planning.calendar import Assignment, Calendar, Choice, viable_plans
from app.planning.service import REASONS, publish_change, write_confirmed_assignments
from app.ports.permission import PermissionUnavailable
from app.services import Services
from app.tools.registry import ToolCtx, registry

REASONS = {
    **REASONS,
    "no_upcoming_arrival": "No upcoming arrival is recorded for this flat.",
    "no_flat": "This job has no confirmed flat.",
    "outside_arrival_window": "The current assignment ends after the safe pre-arrival window.",
    "not_assignable": "This ticket is no longer available for a new assignment.",
    "requires_team_review": "The owning team must review access and confirm the lock work before a field visit.",
}
type PermissionCheck = tuple[str, dict, dict]


@dataclass
class Preview:
    tickets: list[dict]
    evidence: dict
    calendar: Calendar
    changes: dict[int, Choice]
    new_work: dict[int, dict]
    extended_work: dict[int, dict]


def result_text(tickets: list[dict], *, applied: bool) -> str:
    count = sum(item["status"] in {"offered", "proposed"} for item in tickets)
    if applied:
        summary = f"Saved {count} of {len(tickets)} tickets as assignment offers."
    elif count:
        summary = (
            f"{count} of {len(tickets)} tickets have new feasible slots. "
            "Confirm the proposal to save the offers."
        )
    else:
        summary = "No new feasible slots were found for the selected tickets."
    details = [
        f"• Ticket #{item['id']}: {item['reason']}" for item in tickets if item["status"] == "open"
    ]
    return "\n".join([summary, *details])


def _work_for(
    calendar: Calendar, ticket: Row, arrival: Row, *, planned_at: datetime
) -> tuple[dict, dict]:
    unit_id = ticket["unit_id"]
    timezone = calendar.timezone[unit_id]
    deadline = demand.at(arrival, "arrival", timezone) - demand.ARRIVAL_BUFFER
    existing = calendar.work.get(ticket["id"])
    if existing:
        departure = demand.previous_stay(arrival, calendar.stays[unit_id], timezone)
        if (
            existing["kind"] in {"repair", "turnover"}
            and existing["arrival_reservation_id"] is None
            and departure is not None
            and existing["departure_reservation_id"] == departure["resource_id"]
            and existing["window_end"] == existing["window_start"] + demand.UNBOUND_TURNOVER_WINDOW
            and deadline > existing["window_end"]
        ):
            return {
                **existing,
                "arrival_reservation_id": arrival["resource_id"],
                "window_end": deadline,
            }, {}
        # Respect the existing planner window as well as an earlier current arrival.
        return {**existing, "window_end": min(existing["window_end"], deadline)}, {}
    departure = demand.previous_stay(arrival, calendar.stays[unit_id], timezone)
    departure_id = departure["resource_id"] if departure else None
    confirmed = calendar.confirmation(unit_id, departure_id)
    start = confirmed or (demand.at(departure, "departure", timezone) if departure else planned_at)
    work = {
        "ticket_id": ticket["id"],
        "unit_id": unit_id,
        "kind": "repair",
        "arrival_reservation_id": arrival["resource_id"],
        "departure_reservation_id": departure_id,
        "window_start": start,
        "window_end": deadline,
        "duration_minutes": demand.duration(ticket, calendar.units[unit_id]),
        "updated_at": planned_at,
    }
    return {**work, "declined_worker_ids": [], "started_at": None}, work


def _view(
    calendar: Calendar,
    ticket: Row,
    status: str,
    reason: str,
    assignment: Assignment | None = None,
    travel: int | None = None,
) -> dict[str, Any]:
    vendor = calendar.vendors.get(assignment.vendor_id) if assignment else None
    worker = calendar.workers.get(assignment.worker_id) if assignment else None
    return {
        "id": ticket["id"],
        "title": ticket["title"],
        "unit_id": ticket["unit_id"],
        "owner_ref": ticket["owner_ref"],
        "ticket_status": ticket["status"],
        "status": status,
        "worker_id": assignment.worker_id if assignment else None,
        "worker_name": worker["name"] if worker else None,
        "vendor_id": assignment.vendor_id if assignment else None,
        "vendor_name": vendor["name"] if vendor else None,
        "start": assignment.start.isoformat() if assignment else None,
        "end": assignment.end.isoformat() if assignment else None,
        "reason": REASONS[reason],
        "reason_code": reason,
        "travel_minutes": travel,
    }


async def preview(
    tx: Tx,
    services: Services,
    rows: list[Row],
    *,
    reservation_id: str | None,
    planned_at: datetime | None = None,
) -> Preview:
    now = services.now()
    calendar = await Calendar.read(tx, now)
    planned_at = planned_at or now
    views = {}
    new_work = {}
    extended_work = {}
    available_ids = set()
    arrivals = {}
    snapshots = {}
    for ticket in rows:
        tid = ticket["id"]
        unit_id = ticket["unit_id"]
        snapshots[tid] = {
            key: ticket[key]
            for key in ("updated_at", "offer_count", "status", "owner_ref", "worker_id")
        }
        if ticket["kind"] == LOCK_REVIEW:
            views[tid] = _view(calendar, ticket, "open", "requires_team_review")
            continue
        if unit_id not in calendar.places:
            views[tid] = _view(calendar, ticket, "open", "no_flat")
            continue
        if unit_id not in arrivals:
            arrivals[unit_id] = upcoming_stay(
                calendar.stays[unit_id], calendar.timezone[unit_id], now, reservation_id
            )
        arrival = arrivals[unit_id]
        if arrival is None:
            views[tid] = _view(calendar, ticket, "open", "no_upcoming_arrival")
            continue
        work, unpersisted = _work_for(calendar, ticket, arrival, planned_at=planned_at)
        current = calendar.assignment(ticket)
        if current:
            if current.end > work["window_end"]:
                views[tid] = _view(calendar, ticket, "open", "outside_arrival_window", current)
            else:
                views[tid] = _view(calendar, ticket, "already_assigned", "commitment_kept", current)
            continue
        if reason := demand.source_block(ticket):
            views[tid] = _view(calendar, ticket, "open", reason)
            continue
        if ticket["status"] not in {"open", "declined", "offered", "accepted"}:
            views[tid] = _view(calendar, ticket, "open", "not_assignable")
            continue
        previous = calendar.work.get(tid)
        if previous and previous["arrival_reservation_id"] != work["arrival_reservation_id"]:
            extended_work[tid] = {
                key: work[key] for key in ("arrival_reservation_id", "window_end")
            }
        calendar.work[tid] = work
        if unpersisted:
            new_work[tid] = unpersisted
        available_ids.add(tid)

    scope = sorted(arrivals)
    plan = viable_plans(calendar, scope, ticket_ids=available_ids)[0]
    changes = {}
    for tid, choice in plan.items():
        if choice.assignment:
            changes[tid] = choice
        views[tid] = _view(
            calendar,
            calendar.tickets[tid],
            "proposed" if choice.assignment else "open",
            choice.reason_code,
            choice.assignment,
            choice.travel_minutes if choice.assignment else None,
        )
    public_tickets = []
    for ticket in rows:
        item = views[ticket["id"]]
        scope = Scope(unit_id=ticket["unit_id"], fallback_id="operator")
        public_tickets.append({**item, "title": private_text(services, item["title"], scope)})
    return Preview(
        public_tickets,
        {
            "planned_at": planned_at.isoformat(),
            "arrivals": [
                {
                    "unit_id": unit_id,
                    "id": arrival["resource_id"],
                    "at": demand.at(arrival, "arrival", calendar.timezone[unit_id]).isoformat(),
                }
                for unit_id, arrival in arrivals.items()
                if arrival
            ],
            "tickets": jsonable({str(tid): snapshot for tid, snapshot in snapshots.items()}),
        },
        calendar,
        changes,
        new_work,
        extended_work,
    )


async def _require_assignment_permission(
    services: Services, claims: Claims, action: str, resource: dict, context: dict | None = None
) -> None:
    try:
        answer = await services.permission.check(claims.actor(), action, resource, context or {})
    except PermissionUnavailable as exc:
        raise ApiError(
            503, "permission_unavailable", "The permission service is unreachable"
        ) from exc
    if answer.decision == "ask":
        raise ApiError(
            403, "approval_required", answer.reason or "An additional approver is required"
        )
    if answer.decision == "deny":
        raise ApiError(403, "not_permitted", answer.reason or "This assignment is not permitted")


async def permission_checks(
    tx: Tx, services: Services, claims: Claims, proposal: Preview
) -> list[PermissionCheck]:
    assignments = [slot for choice in proposal.changes.values() if (slot := choice.assignment)]
    if not assignments:
        return []
    unit_ids = sorted({slot.unit_id for slot in assignments})
    checks = [("planning:replan", {"unit_ids": unit_ids, "source": "operator_copilot"}, {})]
    permission = registry.get("assign_vendor").permission
    assert permission is not None
    ctx = ToolCtx(services=services, session={}, mode="assist", actor=claims.actor())
    for slot in assignments:
        args = registry.validate(
            "assign_vendor",
            {
                "ticket_id": slot.ticket_id,
                "vendor_id": slot.vendor_id,
                "vendor_reason": REASONS["assigned"],
                "worker_id": slot.worker_id,
                "planned_at": slot.start,
            },
        )
        resource, context = await permission(ctx, tx, args)
        checks.append(
            (
                "tool:assign_vendor",
                {
                    **resource,
                    "type": "ticket",
                    "id": slot.ticket_id,
                    "ticket_id": slot.ticket_id,
                    "property_id": proposal.calendar.places[slot.unit_id].property_id,
                },
                {**context, "worker_id": slot.worker_id},
            )
        )
    return checks


async def authorize(services: Services, claims: Claims, checks: list[PermissionCheck]) -> None:
    for action, resource, context in checks:
        await _require_assignment_permission(services, claims, action, resource, context)


async def commit(tx: Tx, services: Services, claims: Claims, proposal: Preview) -> list[dict]:
    if not proposal.changes:
        raise ApiError(
            409, "no_feasible_assignments", "None of these tickets has a new feasible slot"
        )
    unit_ids = sorted({proposal.calendar.tickets[tid]["unit_id"] for tid in proposal.changes})
    for tid in proposal.changes.keys() & proposal.new_work.keys():
        await tx.insert(planning_work, proposal.new_work[tid])
    for tid in proposal.changes.keys() & proposal.extended_work.keys():
        await tx.set(planning_work, tid, **proposal.extended_work[tid])
    await write_confirmed_assignments(
        tx, services, proposal.calendar, proposal.changes, actor_sub=claims.sub
    )
    tx.after_commit(lambda: publish_change(services, unit_ids))
    return [
        {
            **item,
            "status": "offered",
            "ticket_status": "offered",
            "owner_ref": str(item["vendor_id"]),
        }
        if item["id"] in proposal.changes
        else item
        for item in proposal.tickets
    ]
