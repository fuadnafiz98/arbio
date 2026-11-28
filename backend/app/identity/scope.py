"""Scope filters, in one place (plan section 29).

Every endpoint that lists or reads something for a non-admin persona builds its query
through these functions. Something outside the caller's scope is a 404, so ids cannot
be probed (section 24.1).
"""

from typing import Any

import sqlalchemy as sa
from fastapi import HTTPException

from app.db.models import reservations, tickets, units
from app.db.session import Tx
from app.identity.claims import Claims


def not_found(what: str = "resource") -> HTTPException:
    return HTTPException(404, detail={"code": "not_found", "message": f"No such {what}"})


def guest_reservation(claims: Claims, reservation_id: str | None) -> str:
    """The stay a guest may act on: the one asked for, or their only one."""
    if reservation_id:
        if reservation_id not in claims.reservation_ids:
            raise not_found("reservation")
        return reservation_id
    if not claims.reservation_ids:
        raise not_found("reservation")
    return claims.reservation_ids[0]


def vendor_tickets(claims: Claims) -> list[Any]:
    """Where-clauses limiting tickets to the caller's vendor and, if set, worker."""
    where: list[Any] = [
        tickets.c.owner_type == "vendor",
        tickets.c.owner_ref == str(claims.vendor_id),
    ]
    if claims.worker_id is not None:
        where.append(sa.or_(tickets.c.worker_id.is_(None), tickets.c.worker_id == claims.worker_id))
    return where


async def property_units(tx: Tx, claims: Claims) -> list[str]:
    """Unit ids the property manager may see: their properties' units, or units named directly."""
    rows = await tx.all(
        tx.select(
            units,
            sa.or_(
                units.c.property_id.in_(claims.property_ids),
                units.c.building_id.in_(claims.property_ids),
                units.c.resource_id.in_(claims.property_ids),
            ),
        )
    )
    return [r["resource_id"] for r in rows]


async def check_unit_visible(tx: Tx, claims: Claims, unit_id: str | None) -> None:
    if claims.role == "admin":
        return
    if claims.role == "property_manager" and unit_id in await property_units(tx, claims):
        return
    if claims.role == "guest" and unit_id:
        rows = await tx.all(
            tx.select(
                reservations,
                reservations.c.resource_id.in_(claims.reservation_ids),
                reservations.c.unit_id == unit_id,
            )
        )
        if rows:
            return
    raise not_found()
