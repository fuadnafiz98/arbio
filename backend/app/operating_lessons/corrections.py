"""Record an operations lead's assignment change on a team handover."""

from app.api.deps import ApiError
from app.db.models import assignment_corrections, needs, tickets, units
from app.db.session import Row, Tx
from app.identity.claims import Claims
from app.ingest.redact import Scope
from app.operating_lessons.identity import (
    CLASSIFICATION_REQUIRED,
    assignment_label,
    is_coordination_key,
)
from app.operating_lessons.routing import (
    LOCK_WORK,
    REVIEW_KINDS,
    TRIAGE_TEAM,
    WORK_REVIEW,
    coverage,
    eligible_teams,
    is_learnable_work,
)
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


def eligible_assignment_source(case: Row, unit: Row | None, need: Row, source: Row | None) -> bool:
    return bool(
        case["status"] == "open"
        and case["reservation_id"]
        and unit
        and unit["property_id"]
        and need["status"] in ("open", CLASSIFICATION_REQUIRED)
        and need["case_id"] == case["id"]
        and need["situation_type"] in ("default_unknown", "something_broken", "dirty_flat")
        and need["hypothesis"] not in LOCK_WORK
        and not {"danger", "health", "legal", "money"}.intersection(
            [*(case["flags"] or []), *(need["flags"] or [])]
        )
        and source
        and source["kind"] in ("guest_message", "voice_turn")
        and source["text"]
    )


def can_reclassify_handover(ticket: Row) -> bool:
    return (
        ticket["kind"] == WORK_REVIEW
        and ticket["type"] == "handover"
        and ticket["status"] == "on_hold"
        and ticket["owner_type"] == "team"
        and ticket["owner_ref"] == TRIAGE_TEAM
        and ticket["accepted_at"] is None
        and ticket["planned_at"] is None
        and not ticket["proof"]
        and not (routing_record(ticket).get("initial") or {}).get("lesson_id")
    )


async def work_ticket(tx: Tx, ticket_id: int, *, for_update: bool = False) -> tuple[Row, Row]:
    query = tx.select(tickets, tickets.c.id == ticket_id)
    ticket = await tx.first(query.with_for_update() if for_update else query)
    if (
        ticket is None
        or ticket["kind"] not in REVIEW_KINDS
        or ticket["type"] != "handover"
        or ticket["owner_type"] != "team"
    ):
        raise ApiError(404, "not_found", "No such assignment handover")
    work_type = routing_record(ticket).get("work_type")
    if ticket["kind"] == WORK_REVIEW:
        need = await tx.get(needs, ticket["need_id"])
        identity = need["assignment_identity"] if need else None
        if not is_coordination_key(work_type) or not identity or identity["work_type"] != work_type:
            raise ApiError(409, "work_unconfirmed", "This handover has no confirmed work identity")
    elif work_type not in LOCK_WORK:
        raise ApiError(409, "work_unconfirmed", "This handover has no confirmed work identity")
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


async def assignment_view(
    tx: Tx, services: Services, ticket: Row, unit: Row, correction: Row | None
) -> dict:
    record = routing_record(ticket)
    work_type = record["work_type"]
    teams = await eligible_teams(tx, services, unit, work_type)
    current = next((team for team in teams if team["team"] == ticket["owner_ref"]), None)
    return {
        "ticket_id": ticket["id"],
        "property_id": record["property_id"],
        "work_type": work_type,
        "work_label": assignment_label(work_type) if is_coordination_key(work_type) else None,
        "source_excerpt": record.get("source_excerpt"),
        "can_teach_property": is_learnable_work(work_type),
        "owner_ref": ticket["owner_ref"],
        "status": ticket["status"],
        "eligible_teams": teams,
        "correction": correction,
        "decision": current_decision(ticket, correction, current),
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
    if scope == "property" and not is_learnable_work(work_type):
        raise ApiError(
            422,
            "scope_not_supported",
            "This work type cannot teach a property lesson",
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
        raise ApiError(409, "bad_state", "This handover can no longer be reassigned")
    if owner_ref == ticket["owner_ref"] and ticket["status"] != "on_hold":
        raise ApiError(409, "already_assigned", "This team already owns the handover")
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
