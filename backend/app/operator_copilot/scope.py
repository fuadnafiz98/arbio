"""Limit copilot reads to the operator's saved case or guest stay."""

from datetime import datetime

import sqlalchemy as sa

from app.api.deps import ApiError
from app.db.models import (
    OPEN_TICKET_STATUSES,
    cases,
    properties,
    reservations,
    ticket_links,
    tickets,
    units,
)
from app.db.session import Row, Tx
from app.ingest.redact import HANDLE_RE, Scope
from app.operating_lessons.routing import REVIEW_KINDS
from app.planning import demand
from app.services import Services
from app.timeutil import to_local


def private_text(services: Services, text: str, scope: Scope) -> str:
    scrubbed, _ = services.redactor.scrub(text, scope)
    return HANDLE_RE.sub("[access detail removed]", scrubbed or "")


async def case_scope(
    tx: Tx, case_id: int | None, reservation_id: str | None
) -> tuple[Row | None, Row | None, str | None]:
    case = await tx.get(cases, case_id) if case_id is not None else None
    if case_id is not None and (
        case is None or (reservation_id and case["reservation_id"] != reservation_id)
    ):
        raise ApiError(404, "not_found", "No such case for this stay")
    reservation_id = reservation_id or (case["reservation_id"] if case else None)
    stay = await tx.get(reservations, reservation_id) if reservation_id else None
    if reservation_id and stay is None:
        raise ApiError(404, "not_found", "No such stay")
    unit_id = stay["unit_id"] if stay else case["unit_id"] if case else None
    return case, stay, unit_id


async def work_in_scope(
    tx: Tx,
    *,
    case: Row | None,
    stay: Row | None,
    unit_id: str | None,
    ticket_ids: list[int] | None = None,
) -> list[Row]:
    """Include the case, stay, and same-flat jobs relevant to the next arrival."""
    predicates = []
    if case:
        linked = tx.select_cols(ticket_links, ticket_links.c.ticket_id).where(
            ticket_links.c.subject_type == "case", ticket_links.c.subject_id == case["id"]
        )
        predicates.extend(
            (
                tickets.c.case_id == case["id"],
                tickets.c.case_ids.any(case["id"]),
                tickets.c.id.in_(linked),
            )
        )
    if stay:
        predicates.append(tickets.c.reservation_id == stay["resource_id"])
    if unit_id:
        predicates.append(tickets.c.unit_id == unit_id)
    if not predicates:
        return []
    stmt = tx.select(
        tickets,
        sa.or_(tickets.c.type == "job", tickets.c.kind.in_(REVIEW_KINDS)),
        sa.or_(*predicates),
    )
    if ticket_ids is not None:
        stmt = stmt.where(tickets.c.id.in_(ticket_ids))
    else:
        stmt = stmt.where(tickets.c.status.in_(OPEN_TICKET_STATUSES)).limit(100)
    return await tx.all(
        stmt.order_by(tickets.c.rank_band, tickets.c.due_at.nulls_last(), tickets.c.id)
    )


def upcoming_stay(
    stays: list[Row], timezone: str, now: datetime, exclude: str | None
) -> Row | None:
    return min(
        (
            stay
            for stay in stays
            if stay["resource_id"] != exclude
            and stay["lifecycle_state"] in demand.ARRIVING
            and demand.at(stay, "arrival", timezone) >= now
        ),
        key=lambda stay: (demand.at(stay, "arrival", timezone), stay["resource_id"]),
        default=None,
    )


async def next_arrival(tx: Tx, unit_id: str | None, stay: Row | None, now: datetime) -> dict | None:
    unit = await tx.get(units, unit_id) if unit_id else None
    if unit is None:
        return None
    prop = await tx.get(properties, unit["property_id"]) if unit["property_id"] else None
    timezone = demand.timezone_of(unit, prop)
    candidates = await tx.all(
        tx.select(
            reservations,
            reservations.c.unit_id == unit_id,
            reservations.c.lifecycle_state.in_(demand.ARRIVING),
        )
    )
    booking = upcoming_stay(candidates, timezone, now, stay["resource_id"] if stay else None)
    if booking is None:
        return None
    return {
        "reservation_id": booking["resource_id"],
        "unit_id": unit_id,
        "unit_name": unit["name"],
        "arrival_at": to_local(demand.at(booking, "arrival", timezone), timezone).isoformat(),
        "timezone": timezone,
        "source": "booking record",
        "check_in_time_recorded": bool(booking["check_in_time"]),
    }
