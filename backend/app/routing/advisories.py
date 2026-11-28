"""Turn an external advisory into one Central Ops review with portfolio evidence."""

import re
from typing import Any, Literal

from pydantic import AwareDatetime, BaseModel, Field, ValidationError, model_validator
from sqlalchemy import func, or_

from app.db.models import (
    OPEN_TICKET_STATUSES,
    cases,
    faults,
    knowledge,
    locks,
    needs,
    reservations,
    tickets,
    units,
)
from app.db.session import Row, Tx
from app.ranking.score import rank_ticket
from app.scheduler.handlers.base import LIVE, arrival_at, departure_at
from app.scheduler.handlers.lock_health import LOW_BATTERY
from app.tickets.service import create

Exposure = Literal["loss_of_heat", "cold_access", "exterior_openings"]
HEATING_FAMILIES = ("heating", "hot_water", "boiler", "building_heating")
NOTE_SIGNALS = {
    "cold_access": re.compile(r"\bcold weather\b[^.\n]*\b(gate|door|lock)\b", re.I),
    "exterior_openings": re.compile(
        r"\b(terrace|balcony) door\b[^.\n]*\b(unlocked|not locked|does not lock)\b", re.I
    ),
}


class AdvisoryScope(BaseModel):
    cities: list[str] = Field(min_length=1)
    starts_at: AwareDatetime
    ends_at: AwareDatetime
    review_by: AwareDatetime
    exposures: set[Exposure] = Field(min_length=1)

    @model_validator(mode="after")
    def check_window(self) -> "AdvisoryScope":
        if self.review_by > self.starts_at or self.ends_at <= self.starts_at:
            raise ValueError("The review must be due by the start of a nonempty advisory window")
        return self


def _city_name(city: str) -> str:
    normalized = city.strip().casefold()
    return "wien" if normalized == "vienna" else normalized


def _unit_scope(unit: Row) -> set[str]:
    return {
        ref
        for ref in (unit["resource_id"], unit["building_id"], unit["property_id"], unit["city_id"])
        if ref
    }


async def _scan(tx: Tx, scope: AdvisoryScope) -> tuple[list[dict], list[dict]]:
    cities = {_city_name(city) for city in scope.cities}
    if "wien" in cities:
        cities.add("vienna")
    affected = {
        unit["resource_id"]: unit
        for unit in await tx.all(
            tx.select(units, func.lower(units.c.city).in_(cities)).order_by(units.c.resource_id)
        )
    }
    unit_scopes = {unit_id: _unit_scope(unit) for unit_id, unit in affected.items()}
    evidence: list[dict] = []
    if "loss_of_heat" in scope.exposures:
        scopes = {ref for refs in unit_scopes.values() for ref in refs}
        open_faults = await tx.all(
            tx.select(
                faults,
                faults.c.status == "open",
                faults.c.scope_id.in_(scopes),
                faults.c.family.in_(HEATING_FAMILIES),
                or_(faults.c.effective_from.is_(None), faults.c.effective_from < scope.ends_at),
                or_(faults.c.effective_to.is_(None), faults.c.effective_to > scope.starts_at),
            ).order_by(faults.c.id)
        )
        evidence.extend(
            {"unit_id": unit_id, "exposure": "loss_of_heat", "source_ref": f"fault:{fault['id']}"}
            for fault in open_faults
            for unit_id, refs in unit_scopes.items()
            if fault["scope_id"] in refs
        )
        jobs = await tx.all(
            tx.select(
                tickets,
                tickets.c.unit_id.in_(affected),
                tickets.c.type == "job",
                tickets.c.trade == "heating",
                tickets.c.status.in_(OPEN_TICKET_STATUSES),
            ).order_by(tickets.c.id)
        )
        evidenced_units = {item["unit_id"] for item in evidence}
        evidence.extend(
            {
                "unit_id": job["unit_id"],
                "exposure": "loss_of_heat",
                "source_ref": f"ticket:{job['id']}",
            }
            for job in jobs
            if job["unit_id"] not in evidenced_units
        )
        # A repair can still be waiting for approval before it has a job ticket.
        evidenced_units.update(job["unit_id"] for job in jobs)
        reports = await tx.all(
            tx.select_cols(needs, needs.c.id, cases.c.unit_id)
            .join(
                cases,
                (needs.c.case_id == cases.c.id)
                & (needs.c.organisation_id == cases.c.organisation_id),
            )
            .where(
                cases.c.unit_id.in_(affected.keys() - evidenced_units),
                cases.c.status == "open",
                needs.c.status == "open",
                needs.c.situation_type.in_(("something_broken", "building_outage")),
                needs.c.hypothesis.in_(HEATING_FAMILIES),
            )
            .order_by(needs.c.id)
        )
        evidence.extend(
            {
                "unit_id": report["unit_id"],
                "exposure": "loss_of_heat",
                "source_ref": f"need:{report['id']}",
            }
            for report in reports
        )
    if "cold_access" in scope.exposures:
        low_locks = await tx.all(
            tx.select(
                locks,
                locks.c.unit_id.in_(affected),
                or_(locks.c.battery < LOW_BATTERY, locks.c.status == "offline"),
            ).order_by(locks.c.resource_id)
        )
        evidence.extend(
            {
                "unit_id": lock["unit_id"],
                "exposure": "cold_access",
                "source_ref": lock["resource_id"],
                "battery_pct": lock["battery"],
                "status": lock["status"],
            }
            for lock in low_locks
        )
    note_exposures = sorted(scope.exposures & NOTE_SIGNALS.keys())
    if note_exposures and affected:
        for note in await tx.all(tx.select(knowledge).order_by(knowledge.c.resource_id)):
            included = {
                link["resourceId"] for link in note["links"] if link.get("linkMode") == "include"
            }
            for exposure in note_exposures:
                if NOTE_SIGNALS[exposure].search(note["body"]):
                    evidence.extend(
                        {
                            "unit_id": unit_id,
                            "exposure": exposure,
                            "source_ref": note["resource_id"],
                        }
                        for unit_id, refs in unit_scopes.items()
                        if refs & included
                    )

    at_risk_units = {item["unit_id"] for item in evidence}
    stays = await tx.all(
        tx.select(
            reservations,
            reservations.c.unit_id.in_(affected),
            reservations.c.lifecycle_state.in_(LIVE),
            reservations.c.arrival_date <= scope.ends_at.date(),
            reservations.c.departure_date >= scope.starts_at.date(),
        ).order_by(reservations.c.arrival_date, reservations.c.resource_id)
    )
    affected_stays = [
        {
            "reservation_id": stay["resource_id"],
            "unit_id": stay["unit_id"],
            "arrival_at": arrival_at(stay).isoformat(),
            "arrival_in_window": scope.starts_at <= arrival_at(stay) < scope.ends_at,
            "known_exposure": stay["unit_id"] in at_risk_units,
        }
        for stay in stays
        if arrival_at(stay) < scope.ends_at and departure_at(stay) > scope.starts_at
    ]
    return evidence, affected_stays


async def record_advisory(tx: Tx, services: Any, event: Row) -> None:
    """Scope when the data is usable. Preserve an operator review for raw bulletins."""
    goal_key = f"portfolio_readiness:event:{event['id']}"
    if await tx.first(tx.select(tickets, tickets.c.goal_key == goal_key)):
        return
    try:
        scope = AdvisoryScope.model_validate((event["refs"] or {}).get("readiness_advisory"))
    except ValidationError:
        scope = None

    if scope is None:
        body = "Confirm the advisory area, time window and relevant portfolio exposures."
        evidence, stays = [], []
    else:
        body = (
            "Review the listed exposures and stays. Confirm any action before making commitments."
        )
        evidence, stays = await _scan(tx, scope)
    ticket, _ = await create(
        tx,
        services,
        type="handover",
        kind="portfolio_readiness",
        title="Review portfolio advisory",
        owner_type="team",
        owner_ref="central_ops",
        due_at=scope.review_by if scope else services.now(),
        goal_key=goal_key,
        brief={
            "body": body,
            "bulletin": (event["text"] or "")[:1000],
            "event_id": event["id"],
            "scope_status": "scoped" if scope else "needs_review",
            "scope": scope.model_dump(mode="json") if scope else None,
            "exposures": evidence,
            "stays": stays,
        },
    )
    await rank_ticket(tx, services, ticket["id"])
