"""Feasibility and candidate schedules against one shared field-work calendar."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from app.db.models import (
    planning_checkouts,
    planning_work,
    properties,
    reservations,
    tickets,
    units,
    vendor_areas,
    vendor_hours,
    vendor_services,
    vendor_time_off,
    vendor_workers,
    vendors,
)
from app.db.session import Row, Tx
from app.planning import demand
from app.vendors.availability import not_before, slots_from_rows, subtract
from app.vendors.match import Place, area_covers, distance_km, norm_city

STEP = timedelta(minutes=15)
IN_SERVICE = {"offered", "accepted", "blocked", "on_hold"}
MIN = datetime.min.replace(tzinfo=UTC)
MAX = datetime.max.replace(tzinfo=UTC)


@dataclass(frozen=True)
class Assignment:
    ticket_id: int
    unit_id: str
    vendor_id: int | None
    worker_id: int | None
    start: datetime
    end: datetime

    @property
    def person_key(self) -> str:
        return f"worker:{self.worker_id}" if self.worker_id else f"vendor:{self.vendor_id}"


@dataclass(frozen=True)
class Candidate:
    assignment: Assignment
    travel_minutes: int
    booked_minutes: int
    internal: bool


@dataclass(frozen=True)
class Choice:
    assignment: Assignment | None
    reason_code: str
    travel_minutes: int = 0
    booked_minutes: int = 0


@dataclass
class Calendar:
    now: datetime
    work: dict[int, Row]
    tickets: dict[int, Row]
    units: dict[str, Row]
    places: dict[str, Place]
    stays: dict[str, list[Row]]
    checkouts: dict[str, Row]
    vendors: dict[int, Row]
    workers: dict[int, Row]
    services: dict[int, list[Row]]
    areas: dict[int, list[Row]]
    hours: dict[tuple[int, int | None], list[Row]]
    time_off: dict[tuple[int, int | None], list[tuple[datetime, datetime]]]
    timezone: dict[str, str]

    @classmethod
    async def read(cls, tx: Tx, now: datetime) -> "Calendar":
        async def by_id(table, key="id"):
            return {row[key]: row for row in await tx.all(tx.select(table))}

        async def group(table, key):
            grouped = defaultdict(list)
            for row in await tx.all(tx.select(table)):
                grouped[key(row)].append(row)
            return grouped

        units_by_id = await by_id(units, "resource_id")
        props = await by_id(properties, "resource_id")
        places = {}
        timezone = {}
        for uid, unit in units_by_id.items():
            prop = props.get(unit["property_id"])
            building = props.get(unit["building_id"])
            address = building or prop or {}
            places[uid] = Place(
                uid,
                unit["name"],
                unit["city"] or (prop["city"] if prop else None),
                address.get("postcode") or (prop["postcode"] if prop else None),
                address.get("lat")
                if address.get("lat") is not None
                else (prop["lat"] if prop else None),
                address.get("lon")
                if address.get("lon") is not None
                else (prop["lon"] if prop else None),
                unit["building_id"],
                unit["property_id"],
                unit["city_id"],
            )
            timezone[uid] = demand.timezone_of(unit, prop)
        shifts = await group(vendor_hours, lambda row: (row["vendor_id"], row["worker_id"]))
        off = await group(vendor_time_off, lambda row: (row["vendor_id"], row["worker_id"]))
        time_off = {
            identity: [
                (entry["period"].lower or MIN, entry["period"].upper or MAX) for entry in rows
            ]
            for identity, rows in off.items()
            if rows
        }
        return cls(
            now,
            await by_id(planning_work, "ticket_id"),
            await by_id(tickets),
            units_by_id,
            places,
            await group(reservations, lambda row: row["unit_id"]),
            await by_id(planning_checkouts, "reservation_id"),
            await by_id(vendors),
            await by_id(vendor_workers),
            await group(vendor_services, lambda row: row["vendor_id"]),
            await group(vendor_areas, lambda row: row["vendor_id"]),
            shifts,
            time_off,
            timezone,
        )

    def assignment(self, job: Row) -> Assignment | None:
        start = job["planned_at"]
        if not start or not job["unit_id"] or job["status"] not in IN_SERVICE:
            return None
        if job["owner_type"] != "vendor" or not str(job["owner_ref"]).isdigit():
            return None
        work = self.work.get(job["id"])
        if work and work["started_at"]:
            start = work["started_at"]
        minutes = (
            work["duration_minutes"]
            if work
            else demand.duration(job, self.units.get(job["unit_id"]))
        )
        end = start + timedelta(minutes=minutes)
        if work and work["started_at"] and work["reserved_period"]:
            end = work["reserved_period"].upper
        if work and work["started_at"] and end <= self.now:
            # Until the technician finishes, the unit and the person remain busy.
            end = self.now.replace(second=0, microsecond=0) + timedelta(
                minutes=30 - self.now.minute % 15,
            )
        return Assignment(
            job["id"], job["unit_id"], int(job["owner_ref"]), job["worker_id"], start, end
        )

    def confirmation(self, unit_id: str, reservation_id: str | None) -> datetime | None:
        if not reservation_id:
            return None
        evidence = self.checkouts.get(reservation_id)
        if evidence and evidence["unit_id"] == unit_id:
            return evidence["confirmed_at"]
        return None

    def vacancy_proven(self, unit_id: str, reservation_id: str) -> bool:
        if self.confirmation(unit_id, reservation_id):
            return True
        stay = next(
            (stay for stay in self.stays[unit_id] if stay["resource_id"] == reservation_id), None
        )
        return bool(stay and stay["lifecycle_state"] in demand.DEPARTED)

    def occupied(self, work: Row, start: datetime, end: datetime, *, forecast: bool) -> bool:
        unit_id = work["unit_id"]
        previous = work["departure_reservation_id"]
        if not forecast and previous and not self.vacancy_proven(unit_id, previous):
            return True
        for stay in self.stays[unit_id]:
            if stay["lifecycle_state"] not in demand.OCCUPIED:
                continue
            stay_id = stay["resource_id"]
            begin = demand.at(stay, "arrival", self.timezone[unit_id])
            confirmed = self.confirmation(unit_id, stay_id)
            if stay["lifecycle_state"] in {"during_stay", "checked_in", "in_house"}:
                begin = min(begin, self.now)
                until = confirmed or (
                    max(self.now, demand.at(stay, "departure", self.timezone[unit_id]))
                    if forecast and stay_id == previous
                    else MAX
                )
            else:
                until = confirmed or demand.at(stay, "departure", self.timezone[unit_id])
                if not forecast and begin <= self.now and until <= self.now and not confirmed:
                    until = MAX
                elif begin > self.now:
                    begin -= demand.ARRIVAL_BUFFER
            if begin < end and start < until:
                return True
        return False

    def travel(self, from_id: str, to_id: str) -> int | None:
        if from_id == to_id:
            return 0
        other, place = self.places.get(from_id), self.places.get(to_id)
        if not other or not place:
            return 45
        if other.city and place.city and norm_city(other.city) != norm_city(place.city):
            return None
        if other.building_id and place.building_id == other.building_id:
            return 10
        km = distance_km((other.lat, other.lon), (place.lat, place.lon))
        return max(20, round(10 + km * 4)) if km is not None else 30

    def fits(self, proposed: Assignment, scheduled: list[Assignment]) -> tuple[bool, int, int]:
        travel = 0
        booked = 0
        vendor = self.vendors[proposed.vendor_id]
        team_concurrency = [(proposed.start, 1), (proposed.end, -1)]
        for other in scheduled:
            if other.ticket_id == proposed.ticket_id:
                continue
            overlap = proposed.start < other.end and other.start < proposed.end
            if other.unit_id == proposed.unit_id and overlap:
                return False, 0, 0
            if other.vendor_id != proposed.vendor_id:
                continue
            if overlap:
                team_concurrency.extend(
                    ((max(proposed.start, other.start), 1), (min(proposed.end, other.end), -1))
                )
            same_person = (
                other.worker_id == proposed.worker_id
                or other.worker_id is None
                or proposed.worker_id is None
            )
            if not same_person:
                continue
            if overlap:
                return False, 0, 0
            if other.start.astimezone(UTC).date() == proposed.start.astimezone(UTC).date():
                booked += round((other.end - other.start).total_seconds() / 60)
            gap = max(proposed.start - other.end, other.start - proposed.end)
            if gap >= timedelta(hours=6):
                continue
            minutes = self.travel(other.unit_id, proposed.unit_id)
            if minutes is None or gap < timedelta(minutes=minutes):
                return False, 0, 0
            travel = max(travel, minutes)
        active = 0
        for _, change in sorted(team_concurrency):
            active += change
            if active > vendor["max_parallel_jobs"]:
                return False, 0, 0
        return True, travel, booked

    def eligible(self, work: Row, job: Row):
        required = set(job["skills"] or [])
        place = self.places[work["unit_id"]]
        designated = ((job["brief"] or {}).get("quote") or {}).get("vendor_id")
        for vendor_id, vendor in sorted(self.vendors.items()):
            if vendor["status"] != "active" or vendor_id in job["excluded_vendor_ids"]:
                continue
            if designated is not None and vendor_id != designated:
                continue
            offered = [row for row in self.services[vendor_id] if row["trade"] == job["trade"]]
            if not offered or not required <= {skill for row in offered for skill in row["skills"]}:
                continue
            if not any(
                area_covers(area, place.city, place.postcode) for area in self.areas[vendor_id]
            ):
                continue
            lead = min(row["lead_time_days"] for row in offered)
            staff = sorted(
                wid for wid, row in self.workers.items() if row["vendor_id"] == vendor_id
            )
            for worker_id in staff or [None]:
                if worker_id and (
                    self.workers[worker_id]["status"] != "active"
                    or worker_id in work["declined_worker_ids"]
                ):
                    continue
                yield vendor, worker_id, lead

    def shifts(self, vendor_id: int, worker_id: int | None, start: datetime, end: datetime):
        base = [
            slot
            for slot in slots_from_rows(self.hours[(vendor_id, None)], start, end)
            if slot.mode == "regular"
        ]
        individual = self.hours[(vendor_id, worker_id)]
        if worker_id is not None and individual:
            mine = slots_from_rows(individual, start, end)
            base = [
                type(slot)(
                    max(slot.start, own.start),
                    min(slot.end, own.end),
                    slot.mode,
                    slot.callout_eur,
                    slot.price_note,
                    slot.day,
                )
                for slot in base
                for own in mine
                if own.mode == "regular" and own.start < slot.end and slot.start < own.end
            ]
        unavailable = list(self.time_off.get((vendor_id, None), []))
        if worker_id is not None:
            unavailable.extend(self.time_off.get((vendor_id, worker_id), []))
        return subtract(base, unavailable)

    def candidates(
        self,
        work: Row,
        job: Row,
        start: datetime,
        scheduled: list[Assignment],
    ) -> tuple[list[Candidate], str]:
        delta = timedelta(minutes=work["duration_minutes"])
        deadline = work["window_end"]
        if start + delta > deadline:
            return [], "window_too_short"
        found = {}
        qualified = False
        had_shift = False
        had_vacant_slot = False
        for vendor, worker_id, lead_days in self.eligible(work, job):
            qualified = True
            lower = max(start, not_before(self.now, lead_days))
            shifts = self.shifts(vendor["id"], worker_id, lower, deadline)
            for slot in shifts:
                first = max(lower, slot.start)
                if first.second or first.microsecond or first.minute % 15:
                    first = first.replace(second=0, microsecond=0) + timedelta(
                        minutes=15 - first.minute % 15
                    )
                possible = []
                while first + delta <= slot.end:
                    had_shift = True
                    if not self.occupied(work, first, first + delta, forecast=True):
                        had_vacant_slot = True
                        assignment = Assignment(
                            job["id"],
                            work["unit_id"],
                            vendor["id"],
                            worker_id,
                            first,
                            first + delta,
                        )
                        fits, travel, booked = self.fits(assignment, scheduled)
                        if fits:
                            possible.append(
                                Candidate(assignment, travel, booked, vendor["internal"])
                            )
                    first += STEP
                for candidate in possible[:3]:
                    found[candidate.assignment] = candidate
        reason = (
            "qualified_coverage_missing"
            if not qualified
            else "shift_unavailable"
            if not had_shift
            else "vacancy_unavailable"
            if not had_vacant_slot
            else "capacity_or_travel"
        )
        return list(found.values()), reason

    def existing_valid(
        self,
        work: Row,
        job: Row,
        assignment: Assignment,
        start: datetime,
        scheduled: list[Assignment],
    ) -> bool:
        # An accepted commitment already satisfied the original vendor's lead time.
        if (
            assignment.start < max(work["window_start"], start)
            or assignment.end > work["window_end"]
        ):
            return False
        if not any(
            vendor["id"] == assignment.vendor_id and worker == assignment.worker_id
            for vendor, worker, _ in self.eligible(work, job)
        ):
            return False
        if self.occupied(work, assignment.start, assignment.end, forecast=True):
            return False
        shifts = self.shifts(
            assignment.vendor_id, assignment.worker_id, assignment.start, assignment.end
        )
        return (
            any(s.start <= assignment.start and s.end >= assignment.end for s in shifts)
            and self.fits(assignment, scheduled)[0]
        )


def _completed_at(job: Row) -> datetime:
    result = job["result"] or {}
    for value in (result.get("done_at"), result.get("finished_at")):
        if value:
            try:
                timestamp = datetime.fromisoformat(value)
                if timestamp.tzinfo:
                    return timestamp
            except ValueError:
                pass
    return job["updated_at"]


def dependencies(calendar: Calendar, job: Row, selected: dict[int, Choice]) -> datetime | None:
    found = []
    for dep_id in job["depends_on"]:
        dep = calendar.tickets.get(dep_id)
        if dep and dep["status"] == "proven":
            found.append(_completed_at(dep))
        elif dep_id in selected and selected[dep_id].assignment:
            found.append(selected[dep_id].assignment.end)
        elif dep_id not in selected and dep and (assigned := calendar.assignment(dep)):
            found.append(assigned.end)
        else:
            return None
    return max(found, default=MIN)


def _ordered(calendar: Calendar, target: dict[int, Row]) -> list[int]:
    priority = {"repair": 0, "turnover": 1, "prearrival": 2, "neglected_work": 3}
    queued = sorted(
        target,
        key=lambda tid: (
            target[tid]["arrival_reservation_id"] is None,
            target[tid]["window_end"],
            priority[target[tid]["kind"]],
            calendar.tickets[tid]["created_at"],
            tid,
        ),
    )
    ordered = []
    pending = set(queued)
    while pending:
        ready = next(
            (
                tid
                for tid in queued
                if tid in pending and not pending.intersection(calendar.tickets[tid]["depends_on"])
            ),
            None,
        )
        if ready is None:
            ordered.extend(tid for tid in queued if tid in pending)
            break
        ordered.append(ready)
        pending.remove(ready)
    return ordered


def _preference(candidate: Candidate, profile: str) -> tuple[Any, ...]:
    slot = candidate.assignment
    if profile == "balanced":
        return (
            candidate.booked_minutes,
            slot.start,
            candidate.travel_minutes,
            not candidate.internal,
        )
    if profile == "travel":
        return (
            candidate.travel_minutes,
            slot.start,
            candidate.booked_minutes,
            not candidate.internal,
        )
    if profile == "alternate":
        return (
            slot.start,
            candidate.booked_minutes,
            -(slot.worker_id or 0),
            not candidate.internal,
        )
    return (slot.start, candidate.travel_minutes, candidate.booked_minutes, not candidate.internal)


def schedule(
    calendar: Calendar,
    unit_ids: list[str],
    profile: str,
    *,
    ticket_ids: set[int] | None = None,
) -> dict[int, Choice]:
    target = {
        tid: work
        for tid, work in calendar.work.items()
        if work["unit_id"] in unit_ids
        and (ticket_ids is None or tid in ticket_ids)
        and tid in calendar.tickets
        and calendar.tickets[tid]["status"] not in demand.TERMINAL
    }
    scheduled = [
        assign
        for job in calendar.tickets.values()
        if (assign := calendar.assignment(job))
        and (job["id"] not in target or target[job["id"]]["started_at"] or not job["depends_on"])
    ]
    selected: dict[int, Choice] = {}
    for tid in _ordered(calendar, target):
        work = target[tid]
        job = calendar.tickets[tid]
        existing = calendar.assignment(job)
        if work["started_at"] or job["status"] == "done_claimed":
            selected[tid] = Choice(
                existing, "in_progress" if work["started_at"] and existing else "awaiting_proof"
            )
            continue
        scheduled = [assignment for assignment in scheduled if assignment.ticket_id != tid]
        if reason := demand.source_block(job):
            if existing:
                scheduled.append(existing)
            selected[tid] = Choice(existing, reason)
            continue
        after = dependencies(calendar, job, selected)
        if after is None:
            selected[tid] = Choice(None, "waiting_on_dependency")
            continue
        start = max(calendar.now, work["window_start"], after)
        existing_start = max(calendar.now, after)
        if existing and calendar.existing_valid(work, job, existing, existing_start, scheduled):
            scheduled.append(existing)
            selected[tid] = Choice(existing, "commitment_kept")
            continue
        candidates, reason = calendar.candidates(work, job, start, scheduled)
        if not candidates:
            selected[tid] = Choice(None, reason)
            continue
        choice = min(candidates, key=lambda item: _preference(item, profile))
        scheduled.append(choice.assignment)
        selected[tid] = Choice(
            choice.assignment, "assigned", choice.travel_minutes, choice.booked_minutes
        )
    return selected


def viable_plans(
    calendar: Calendar, unit_ids: list[str], *, ticket_ids: set[int] | None = None
) -> list[dict[int, Choice]]:
    plans = []
    signatures = set()
    for profile in ("earliest", "balanced", "travel", "alternate"):
        plan = schedule(calendar, unit_ids, profile, ticket_ids=ticket_ids)
        signature = tuple(
            (ticket_id, choice.assignment, choice.reason_code) for ticket_id, choice in plan.items()
        )
        if signature not in signatures:
            signatures.add(signature)
            plans.append(plan)

    # An alternative must cover as many arrival-critical jobs and as much other
    # work as the best option before the model chooses between calendars.
    def coverage(plan):
        scheduled = [(tid, choice) for tid, choice in plan.items() if choice.assignment]
        return (
            sum(bool(calendar.work[tid]["arrival_reservation_id"]) for tid, _ in scheduled),
            len(scheduled),
        )

    best = max(coverage(plan) for plan in plans)
    return [plan for plan in plans if coverage(plan) == best]
