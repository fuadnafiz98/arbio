"""Turn bookings and existing jobs into dated work without duplicating tickets."""

import re
from collections import defaultdict
from datetime import datetime, time, timedelta
from typing import Any

from app.db.models import (
    planning_checkouts,
    planning_work,
    properties,
    reservations,
    tickets,
    units,
)
from app.db.session import Row, Tx
from app.gate.hard_rules import BUILDING_SYSTEMS
from app.tickets import decisions, service
from app.timeutil import combine_local, tz_name_for_city

ARRIVING = {"booked", "confirmed", "pre_checkin"}
OCCUPIED = ARRIVING | {"during_stay", "checked_in", "in_house"}
DEPARTED = {"post_checkout", "completed", "checked_out"}
TERMINAL = {"cancelled", "expired", "proven", "decided"}
HORIZON = timedelta(days=2)
ARRIVAL_BUFFER = timedelta(minutes=30)
NEGLECT_AGE = timedelta(days=2)
WAITING_FOR_PARTS = re.compile(
    r"wait(?:ing)? (?:for|on) (?:the |a )?part|when the part arrives", re.I
)


def at(stay: Row, side: str, timezone: str) -> datetime:
    day, clock, default = (
        ("arrival_date", "check_in_time", time(15))
        if side == "arrival"
        else ("departure_date", "check_out_time", time(10))
    )
    try:
        value = time.fromisoformat(stay[clock]) if stay[clock] else default
    except ValueError:
        value = default
    return combine_local(stay[day], value, timezone)


def timezone_of(unit: Row, prop: Row | None) -> str:
    return prop["timezone"] if prop and prop["timezone"] else tz_name_for_city(unit["city"])


def settings(job: Row) -> dict:
    value = (job["brief"] or {}).get("planning")
    return value if isinstance(value, dict) else {}


def duration(job: Row, unit: Row | None = None) -> int:
    minutes = settings(job).get("duration_minutes")
    if type(minutes) is int and 5 <= minutes <= 480:
        return minutes
    if job["kind"] == "prearrival_check":
        return 20
    if job["trade"] == "cleaning":
        beds = max(0, unit["bedrooms"] or 0) if unit else 1
        return min(120, 45 + 15 * beds)
    return 45


def prerequisites(job: Row) -> bool:
    configured = settings(job).get("required_before_arrival")
    if configured is not None:
        return configured is True
    return job["rank_band"] <= 2 and bool(job["fault_id"] or job["need_id"])


def source_block(job: Row) -> str | None:
    if BUILDING_SYSTEMS.search(f"{job['title']} {(job['brief'] or {}).get('body', '')}"):
        return "building_approval_required"
    if not decisions.repair_authorized(job):
        return "repair_approval_required"
    if job["status"] == "on_hold":
        return "on_hold"
    if job["status"] == "blocked":
        brief = job["brief"] or {}
        if WAITING_FOR_PARTS.search(f"{job['title']} {brief.get('notes', '')}"):
            return "waiting_for_parts"
        return "job_blocked"
    if not job["trade"]:
        return "missing_trade"
    return None


async def _record(
    tx: Tx,
    current: dict[int, Row],
    job: Row,
    now: datetime,
    kind: str,
    start: datetime,
    end: datetime,
    unit: Row,
    *,
    arrival: Row | None = None,
    departure: Row | None = None,
) -> None:
    values = {
        "unit_id": job["unit_id"],
        "kind": kind,
        "arrival_reservation_id": arrival["resource_id"] if arrival else None,
        "departure_reservation_id": departure["resource_id"] if departure else None,
        "window_start": start,
        "window_end": end,
        "duration_minutes": duration(job, unit),
    }
    old = current.get(job["id"])
    if old is None:
        await tx.insert(planning_work, {"ticket_id": job["id"], "updated_at": now, **values})
    elif any(old[key] != value for key, value in values.items()):
        if old["unit_id"] != job["unit_id"]:
            values.update(person_key=None, reserved_period=None)
        await tx.set(planning_work, job["id"], updated_at=now, **values)


async def _job(
    tx: Tx,
    services: Any,
    unit: Row,
    stay: Row,
    jobs: list[Row],
    *,
    clean: bool,
    deadline: datetime,
    previous: list[int],
) -> Row:
    stay_id = stay["resource_id"]
    key = f"reservation:{stay_id}:{'departure_clean' if clean else 'prearrival_check'}"
    present = next(
        (
            job
            for job in jobs
            if job["goal_key"] == key and job["status"] not in {"cancelled", "expired"}
        ),
        None,
    )
    if present is None and clean:
        present = next(
            (
                job
                for job in jobs
                if job["reservation_id"] == stay_id
                and job["trade"] == "cleaning"
                and "departure clean" in job["title"].lower()
                and job["status"] not in {"cancelled", "expired"}
            ),
            None,
        )
    if present:
        if present["status"] == "proven":
            return present
        brief = present["brief"] or {}
        old_derived = set(brief.get("operations_dependencies", []))
        explicit = set(present["depends_on"]) - old_derived
        dependencies = sorted(explicit | set(previous))
        if dependencies != present["depends_on"]:
            return (
                await tx.set(
                    tickets,
                    present["id"],
                    depends_on=dependencies,
                    brief={**brief, "operations_dependencies": previous},
                )
                or present
            )
        return present
    title = f"Departure clean {unit['name']}" if clean else f"Check {unit['name']} before arrival"
    checklist = (
        ["Clean and reset the flat", "Attach a photo of the ready flat"]
        if clean
        else [
            "Check entry, guest setup and the flat after cleaning",
            "Record what you checked and any open problems",
        ]
    )
    row, _ = await service.create(
        tx,
        services,
        type="job",
        title=title,
        unit_id=unit["resource_id"],
        reservation_id=stay_id,
        kind="turnover_clean" if clean else "prearrival_check",
        owner_type="team",
        owner_ref="central_ops",
        trade="cleaning" if clean else "handyman",
        skills=["departure_clean"] if clean else ["on_site_check"],
        brief={"body": title, "checklist": checklist, "operations_dependencies": previous},
        due_at=deadline,
        depends_on=previous,
        proof_type="photo" if clean else "staff_note",
        goal_key=key,
        source="operations_plan",
    )
    jobs.append(row)
    return row


def _previous(arrival: Row, stays: list[Row], timezone: str) -> Row | None:
    inbound = at(arrival, "arrival", timezone)
    earlier = [
        stay
        for stay in stays
        if stay["resource_id"] != arrival["resource_id"]
        and at(stay, "arrival", timezone) < inbound
        and stay["lifecycle_state"] in OCCUPIED | DEPARTED
    ]
    return max(earlier, key=lambda stay: at(stay, "arrival", timezone), default=None)


async def _unit_work(
    tx: Tx,
    services: Any,
    unit: Row,
    timezone: str,
    stays: list[Row],
    jobs: list[Row],
    current: dict[int, Row],
    checks: dict[str, Row],
    now: datetime,
) -> None:
    upcoming = [
        stay
        for stay in stays
        if stay["lifecycle_state"] in ARRIVING
        and now <= at(stay, "arrival", timezone) <= now + HORIZON
    ]
    previous = {
        _arrival["resource_id"]: _previous(_arrival, stays, timezone) for _arrival in upcoming
    }
    next_in = {
        dep["resource_id"]: arrival
        for arrival in reversed(upcoming)
        if (dep := previous[arrival["resource_id"]]) is not None
    }
    # Discover old jobs and explicitly required repairs before deriving dependencies.
    repairs: list[Row] = []
    for job in jobs:
        previous_work = current.get(job["id"])
        if (
            job["status"] == "proven"
            and previous_work
            and previous_work["kind"] == "repair"
            and upcoming
            and previous_work["arrival_reservation_id"] == upcoming[0]["resource_id"]
        ):
            repairs.append(job)
        if job["status"] in TERMINAL or job["kind"] in {"turnover_clean", "prearrival_check"}:
            continue
        if job["kind"] == "quote_request" and not settings(job).get("required_before_arrival"):
            continue
        if (job["goal_key"] or "").endswith(":departure_clean") or "departure clean" in job[
            "title"
        ].lower():
            continue
        old = job["created_at"] <= now - NEGLECT_AGE or bool(job["due_at"] and job["due_at"] < now)
        required = prerequisites(job)
        if not (old or required or job["id"] in current):
            continue
        arrival = upcoming[0] if upcoming and required else None
        departure = previous[arrival["resource_id"]] if arrival else None
        checkout = checks.get(departure["resource_id"]) if departure else None
        start = (
            checkout["confirmed_at"]
            if checkout
            else (at(departure, "departure", timezone) if departure else now)
        )
        deadline = at(arrival, "arrival", timezone) - ARRIVAL_BUFFER if arrival else now + HORIZON
        if not arrival:
            start = current[job["id"]]["window_start"] if job["id"] in current else now
            # Keep the original search window until it expires. A continuing backlog job gets a new one.
            if job["id"] in current and current[job["id"]]["window_end"] > now:
                deadline = current[job["id"]]["window_end"]
        await _record(
            tx,
            current,
            job,
            now,
            "repair" if arrival else "neglected_work",
            start,
            deadline,
            unit,
            arrival=arrival,
            departure=departure,
        )
        if arrival:
            repairs.append(job)

    cleans: dict[str, Row] = {}
    for departure in stays:
        stay_id = departure["resource_id"]
        if departure["lifecycle_state"] not in OCCUPIED | DEPARTED:
            continue
        checkout = checks.get(stay_id)
        start = checkout["confirmed_at"] if checkout else at(departure, "departure", timezone)
        arrival = next_in.get(stay_id)
        if not arrival and not now - timedelta(days=1) <= start <= now + HORIZON:
            continue
        deadline = (
            at(arrival, "arrival", timezone) - ARRIVAL_BUFFER
            if arrival
            else start + timedelta(hours=8)
        )
        dependencies = [
            job["id"]
            for job in repairs
            if arrival
            and upcoming[0]["resource_id"] == arrival["resource_id"]
            and job["trade"] != "cleaning"
        ]
        clean = await _job(
            tx,
            services,
            unit,
            departure,
            jobs,
            clean=True,
            deadline=deadline,
            previous=dependencies,
        )
        cleans[stay_id] = clean
        await _record(
            tx,
            current,
            clean,
            now,
            "turnover",
            start,
            deadline,
            unit,
            arrival=arrival,
            departure=departure,
        )

    for arrival in upcoming:
        arrival_id = arrival["resource_id"]
        departure = previous[arrival_id]
        related = cleans.get(departure["resource_id"]) if departure else None
        dependencies = [related["id"]] if related else []
        if upcoming[0]["resource_id"] == arrival_id:
            dependencies.extend(job["id"] for job in repairs)
        start = at(departure, "departure", timezone) if departure else now
        if departure and (confirmation := checks.get(departure["resource_id"])):
            start = confirmation["confirmed_at"]
        deadline = at(arrival, "arrival", timezone) - ARRIVAL_BUFFER
        check = await _job(
            tx, services, unit, arrival, jobs, clean=False, deadline=deadline, previous=dependencies
        )
        await _record(
            tx,
            current,
            check,
            now,
            "prearrival",
            start,
            deadline,
            unit,
            arrival=arrival,
            departure=departure,
        )


async def reconcile(tx: Tx, services: Any, unit_ids: list[str], now: datetime) -> None:
    places = await tx.all(
        tx.select(units, units.c.resource_id.in_(unit_ids)).order_by(units.c.resource_id)
    )
    property_rows = {row["resource_id"]: row for row in await tx.all(tx.select(properties))}
    current = {
        row["ticket_id"]: row
        for row in await tx.all(tx.select(planning_work, planning_work.c.unit_id.in_(unit_ids)))
    }
    checks = {
        row["reservation_id"]: row
        for row in await tx.all(
            tx.select(planning_checkouts, planning_checkouts.c.unit_id.in_(unit_ids))
        )
    }
    stays_by_unit: dict[str, list[Row]] = defaultdict(list)
    for stay in await tx.all(
        tx.select(reservations, reservations.c.unit_id.in_(unit_ids)).order_by(
            reservations.c.arrival_date, reservations.c.resource_id
        )
    ):
        stays_by_unit[stay["unit_id"]].append(stay)
    jobs_by_unit: dict[str, list[Row]] = defaultdict(list)
    for job in await tx.all(
        tx.select(tickets, tickets.c.type == "job", tickets.c.unit_id.in_(unit_ids)).order_by(
            tickets.c.id
        )
    ):
        jobs_by_unit[job["unit_id"]].append(job)
    for unit in places:
        uid = unit["resource_id"]
        await _unit_work(
            tx,
            services,
            unit,
            timezone_of(unit, property_rows.get(unit["property_id"])),
            stays_by_unit[uid],
            jobs_by_unit[uid],
            current,
            checks,
            now,
        )

    jobs = {job["id"]: job for group in jobs_by_unit.values() for job in group}
    for work in current.values():
        job = jobs.get(work["ticket_id"]) or await tx.get(tickets, work["ticket_id"])
        if not job:
            continue
        if job["status"] in TERMINAL:
            if work["reserved_period"]:
                await tx.set(
                    planning_work, job["id"], person_key=None, reserved_period=None, updated_at=now
                )
            continue
        if job["source"] != "operations_plan" or work["started_at"]:
            continue
        stay = next(
            (
                stay
                for stay in stays_by_unit[work["unit_id"]]
                if stay["resource_id"] == job["reservation_id"]
            ),
            None,
        )
        if stay:
            if work["kind"] == "prearrival":
                unit = next(unit for unit in places if unit["resource_id"] == stay["unit_id"])
                timezone = timezone_of(unit, property_rows.get(unit["property_id"]))
                if (
                    stay["lifecycle_state"] in ARRIVING
                    and at(stay, "arrival", timezone) <= now + HORIZON
                ):
                    continue
            elif stay["lifecycle_state"] in OCCUPIED | DEPARTED:
                continue
        await service.transition(tx, services, job, "cancelled", by="operations planner")
        await tx.set(
            planning_work, job["id"], person_key=None, reserved_period=None, updated_at=now
        )
