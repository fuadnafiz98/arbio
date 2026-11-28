"""What the scheduler found, and every lock's health (plan section 24.12). Role ``admin``."""

from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from pydantic import AwareDatetime

from app.api.deps import get_services, jsonable, page
from app.db.models import findings, locks, reservations
from app.identity.claims import ADMIN, Claims
from app.scheduler.handlers.base import LIVE, arrival_at, departure_at, local_date, unit_rows
from app.scheduler.handlers.lock_health import lock_flag, units_in_scope
from app.services import Services

router = APIRouter(tags=["findings"])

ServicesDep = Annotated[Services, Depends(get_services)]
AdminDep = Annotated[Claims, Depends(ADMIN)]


@router.get("/findings")
async def list_findings(
    services: ServicesDep,
    _: AdminDep,
    city: str | None = None,
    property: str | None = None,
    check: str | None = None,
    status: str | None = None,
    since: AwareDatetime | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: str | None = None,
) -> dict[str, Any]:
    where = []
    if city:
        where.append(findings.c.city.ilike(city))
    if property:
        where.append(findings.c.property_id == property)
    if check:
        where.append(findings.c.check == check)
    if status:
        where.append(findings.c.status == status)
    if since:
        where.append(findings.c.at >= since)
    async with services.db.tx() as tx:
        rows = await tx.all(
            tx.select(findings, *where).order_by(
                findings.c.at.desc(), findings.c.severity.desc(), findings.c.id.desc()
            )
        )
    items = [
        jsonable(
            {
                "id": f["id"],
                "check": f["check"],
                "summary": f["summary"],
                "situation_type": f["situation_type"],
                "subject_ref": f["subject_ref"],
                "proof": f["proof"],
                "affected_stays": f["affected_stays"],
                "deadline_at": f["deadline_at"],
                "city": f["city"],
                "property_id": f["property_id"],
                "severity": f["severity"],
                "status": f["status"],
                "case_id": f["case_id"],
                "fault_id": f["fault_id"],
                "event_id": f["event_id"],
                "task_id": f["task_id"],
                "at": f["at"],
            }
        )
        for f in rows
    ]
    return page(items, limit, cursor)


@router.get("/reports/devices")
async def devices_report(
    services: ServicesDep,
    _: AdminDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: str | None = None,
) -> dict[str, Any]:
    now = services.now()
    async with services.db.tx() as tx:
        units = await unit_rows(tx)
        lock_rows = await tx.all(tx.select(locks).order_by(locks.c.name))
        stays = await tx.all(
            tx.select(
                reservations,
                reservations.c.lifecycle_state.in_(LIVE),
                reservations.c.departure_date >= local_date(now),
            ).order_by(reservations.c.arrival_date, reservations.c.resource_id)
        )
    items = []
    for lk in lock_rows:
        scope = set(units_in_scope(lk, units))
        nxt: tuple[datetime, str] | None = None
        for r in stays:
            if r["unit_id"] in scope and departure_at(r) > now and arrival_at(r) >= now:
                nxt = (arrival_at(r), r["resource_id"])
                break
        unit = units.get(lk["unit_id"]) if lk["unit_id"] else None
        any_unit = unit or (units[next(iter(scope))] if scope else None)
        items.append(
            jsonable(
                {
                    "id": lk["resource_id"],
                    "name": lk["name"],
                    "kind": lk["kind"],
                    "unit_id": lk["unit_id"],
                    "unit_name": unit["name"] if unit else None,
                    "scope_type": lk["scope_type"],
                    "scope_id": lk["scope_id"],
                    "property_id": any_unit["property_id"] if any_unit else None,
                    "city": any_unit["city"] if any_unit else None,
                    "status": lk["status"],
                    "battery": lk["battery"],
                    "last_seen_at": lk["last_seen_at"],
                    "next_arrival_at": nxt[0] if nxt else None,
                    "next_reservation_id": nxt[1] if nxt else None,
                    "flag": lock_flag(lk),
                }
            )
        )
    return page(items, limit, cursor)
