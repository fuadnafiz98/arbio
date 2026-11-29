"""Record an operations lead's change against the lock handover."""

from app.api.deps import ApiError
from app.db.models import assignment_corrections, tickets, units
from app.db.session import Row, Tx
from app.identity.claims import Claims
from app.ingest.redact import Scope
from app.operating_lessons.routing import INTERIOR_LOCK, LOCK_REVIEW, coverage
from app.ports.permission import PermissionUnavailable
from app.services import Services
from app.tickets import service as ticket_service


async def authorize(services: Services, claims: Claims, action: str, resource: dict) -> None:
    try:
        answer = await services.permission.check(claims.actor(), action, resource, {})
    except PermissionUnavailable as exc:
        raise ApiError(
            503, "permission_unavailable", "The permission service is unreachable"
        ) from exc
    if answer.decision not in ("allow", "notify"):
        raise ApiError(403, "not_permitted", answer.reason or "Not permitted")


def routing_record(ticket: Row) -> dict:
    return (ticket["brief"] or {}).get("assignment_route") or {}


def ticket_scope(ticket: Row | None, property_id: str) -> Scope:
    return Scope(
        reservation_id=ticket["reservation_id"] if ticket else None,
        unit_id=ticket["unit_id"] if ticket else None,
        property_id=property_id,
    )


async def lock_ticket(tx: Tx, ticket_id: int, *, for_update: bool = False) -> tuple[Row, Row]:
    query = tx.select(tickets, tickets.c.id == ticket_id, tickets.c.kind == LOCK_REVIEW)
    ticket = await tx.first(query.with_for_update() if for_update else query)
    if ticket is None:
        raise ApiError(404, "not_found", "No such lock handover")
    unit = await tx.get(units, ticket["unit_id"])
    if unit is None or not unit["property_id"]:
        raise ApiError(409, "property_unknown", "The ticket has no confirmed property")
    if routing_record(ticket).get("property_id") != unit["property_id"]:
        raise ApiError(409, "property_changed", "The ticket property has changed")
    return ticket, unit


async def latest(tx: Tx, ticket_id: int) -> Row | None:
    return await tx.first(
        tx.select(assignment_corrections, assignment_corrections.c.ticket_id == ticket_id)
        .order_by(assignment_corrections.c.id.desc())
        .limit(1)
    )


def current_decision(ticket: Row, correction: Row | None, current: dict | None = None) -> dict:
    if correction is None:
        return routing_record(ticket)["initial"]
    return {
        "team": correction["owner_ref"],
        "status": ticket["status"],
        "reason": correction["reason"],
        "lesson_id": None,
        "source_ticket_id": None,
        "coverage": current,
    }


async def correct(
    tx: Tx,
    services: Services,
    claims: Claims,
    ticket: Row,
    unit: Row,
    *,
    owner_ref: str,
    reason: str,
    scope: str,
) -> tuple[Row, Row]:
    work_type = routing_record(ticket)["work_type"]
    await authorize(
        services,
        claims,
        "assignment:correct",
        {
            "ticket_id": ticket["id"],
            "property_id": unit["property_id"],
            "unit_id": unit["resource_id"],
            "city": unit["city"],
            "work_type": work_type,
            "team": owner_ref,
            "scope": scope,
        },
    )
    if scope == "property" and work_type != INTERIOR_LOCK:
        raise ApiError(
            422,
            "scope_not_supported",
            "Only confirmed interior lock work can teach a property lesson",
        )
    reason, _ = services.redactor.scrub(reason, ticket_scope(ticket, unit["property_id"]))
    previous = await latest(tx, ticket["id"])
    if (
        previous
        and ticket["status"] != "on_hold"
        and ticket["owner_ref"] == owner_ref
        and (
            previous["owner_ref"],
            previous["reason"],
            previous["scope"],
            previous["actor_sub"],
        )
        == (owner_ref, reason, scope, claims.sub)
    ):
        return ticket, previous
    if ticket["status"] not in ("on_hold", "open", "offered", "accepted"):
        raise ApiError(409, "bad_state", "This lock handover can no longer be reassigned")
    if owner_ref == ticket["owner_ref"] and ticket["status"] != "on_hold":
        raise ApiError(409, "already_assigned", "This team already owns the lock handover")
    current = await coverage(services, unit, work_type, owner_ref)
    if not current["eligible"]:
        raise ApiError(409, "coverage_unconfirmed", "The destination is not eligible for this work")
    now = services.now()
    before = current_decision(ticket, previous)
    correction = await tx.insert(
        assignment_corrections,
        {
            "ticket_id": ticket["id"],
            "case_id": ticket["case_id"],
            "property_id": unit["property_id"],
            "work_type": work_type,
            "scope": scope,
            "owner_ref": owner_ref,
            "reason": reason,
            "actor_sub": claims.sub,
            "actor_name": claims.name or claims.sub,
            "before": {**before, "status": ticket["status"]},
            "assigned_at": now,
        },
    )
    updated = await ticket_service.transition(
        tx,
        services,
        ticket,
        "open",
        by=claims.sub,
        owner_ref=owner_ref,
        accepted_by=None,
        accepted_at=None,
        planned_at=None,
        proof=[],
        result=None,
    )
    await ticket_service.add_update(
        tx,
        updated["id"],
        by=claims.sub,
        kind="assignment_corrected",
        at=now,
        body={
            "correction_id": correction["id"],
            "scope": scope,
            "property_id": unit["property_id"],
            "work_type": work_type,
            "previous_team": ticket["owner_ref"],
            "team": owner_ref,
            "reason": reason,
            "coverage": current,
        },
    )
    await ticket_service.notify_sessions(tx, services, updated, "reassigned", by=claims.sub)
    return updated, correction
