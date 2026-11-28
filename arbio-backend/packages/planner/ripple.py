from __future__ import annotations

import inspect
from datetime import date, datetime
from typing import Any

from packages.domain.models import ArbioUnit, CalendarHold, FieldJob, Reservation

# Shift windows per cleaning partner city (from Arbio people.json)
CLEANER_SHIFT_WINDOWS: dict[str, tuple[int, int]] = {
    "berlin": (10 * 60, 18 * 60),  # CleanCrew Berlin: 10:00 - 18:00
    "wien": (9 * 60, 17 * 60),  # Sauber & Co Wien: 09:00 - 17:00
    "vienna": (9 * 60, 17 * 60),
}

INACTIVE_RESERVATION_STATES: frozenset[str] = frozenset(
    {"cancelled", "canceled", "void", "declined", "expired"}
)


async def _maybe_await(value: Any) -> Any:
    if inspect.isawaitable(value):
        return await value
    return value


def _normalize_city(city: str | None) -> str:
    if not city:
        return ""
    c = city.strip().lower()
    if c in ("wien", "vienna"):
        return "vienna"
    return c


def parse_iso_date(value: str | date | datetime) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    raw = str(value).strip()
    if "T" in raw:
        raw = raw.split("T", 1)[0]
    if " " in raw:
        raw = raw.split(" ", 1)[0]
    return date.fromisoformat(raw[:10])


def parse_hhmm_minutes(hhmm: str | None, default_minutes: int) -> int:
    if not hhmm:
        return default_minutes
    raw = hhmm.strip()
    if "T" in raw:
        raw = raw.split("T", 1)[1]
    parts = raw.split(":")
    try:
        hours = int(parts[0])
        minutes = int(parts[1][:2]) if len(parts) > 1 else 0
        return hours * 60 + minutes
    except (ValueError, IndexError):
        return default_minutes


def format_minutes_hhmm(total_minutes: int) -> str:
    clamped = max(0, min(23 * 60 + 59, total_minutes))
    return f"{clamped // 60:02d}:{clamped % 60:02d}"


def dates_overlap_half_open(
    start_a: str | date | datetime,
    end_a: str | date | datetime,
    start_b: str | date | datetime,
    end_b: str | date | datetime,
) -> bool:
    """Half-open interval overlap check for [start_a, end_a) and [start_b, end_b).

    Same-day checkout/check-in (end_a == start_b or end_b == start_a) does NOT overlap.
    """
    a0, a1 = parse_iso_date(start_a), parse_iso_date(end_a)
    b0, b1 = parse_iso_date(start_b), parse_iso_date(end_b)
    if a1 <= a0 or b1 <= b0:
        return False
    return a0 < b1 and b0 < a1


def check_capacity(
    unit: ArbioUnit,
    *,
    number_of_guests: int = 1,
    infants: int = 0,
    pets: int = 0,
) -> tuple[bool, list[str]]:
    """Deterministic unit capacity check for guests, infants, and pets."""
    reasons: list[str] = []
    if number_of_guests > unit.max_occupancy:
        reasons.append(
            f"Guest count {number_of_guests} exceeds maxOccupancy ({unit.max_occupancy}) for {unit.name}."
        )
    if infants > unit.max_infants_allowed:
        reasons.append(
            f"Infants {infants} exceeds maxInfantsAllowed ({unit.max_infants_allowed}) for {unit.name}."
        )
    if pets > unit.max_pets_allowed:
        reasons.append(
            f"Pets {pets} exceeds maxPetsAllowed ({unit.max_pets_allowed}) for {unit.name}."
        )

    # Also inspect house_rules for explicit no-pets lease clauses
    if pets > 0 and isinstance(unit.house_rules, dict):
        pets_allowed = unit.house_rules.get("petsAllowed")
        if pets_allowed is False:
            reasons.append(f"House rules forbid pets in {unit.name}.")

    return (len(reasons) == 0), reasons


async def _get_all_units(repo: Any) -> list[ArbioUnit]:
    if hasattr(repo, "list_units"):
        return list(await _maybe_await(repo.list_units()))
    if hasattr(repo, "units") and isinstance(repo.units, dict):
        return list(repo.units.values())
    return []


async def _get_unit_reservations(repo: Any, unit_id: str) -> list[Reservation]:
    if hasattr(repo, "get_reservations_for_unit"):
        return list(await _maybe_await(repo.get_reservations_for_unit(unit_id)))
    if hasattr(repo, "list_reservations"):
        all_res = await _maybe_await(repo.list_reservations())
        return [r for r in all_res if r.unit_resource_id == unit_id]
    if hasattr(repo, "reservations") and isinstance(repo.reservations, dict):
        return [r for r in repo.reservations.values() if r.unit_resource_id == unit_id]
    return []


async def _get_calendar_holds(repo: Any, unit_id: str | None = None) -> list[CalendarHold]:
    if hasattr(repo, "list_calendar_holds"):
        try:
            holds = await _maybe_await(repo.list_calendar_holds(unit_id=unit_id))
        except TypeError:
            holds = await _maybe_await(repo.list_calendar_holds())
            if unit_id:
                holds = [h for h in holds if h.unit_resource_id == unit_id]
        return list(holds)
    if hasattr(repo, "calendar_holds") and isinstance(repo.calendar_holds, dict):
        holds = list(repo.calendar_holds.values())
        return [h for h in holds if not unit_id or h.unit_resource_id == unit_id]
    return []


async def _get_jobs(repo: Any, unit_id: str | None = None) -> list[FieldJob]:
    if hasattr(repo, "list_jobs"):
        try:
            jobs = await _maybe_await(repo.list_jobs(unit_id=unit_id))
        except TypeError:
            jobs = await _maybe_await(repo.list_jobs())
            if unit_id:
                jobs = [j for j in jobs if j.unit_resource_id == unit_id]
        return list(jobs)
    if hasattr(repo, "jobs") and isinstance(repo.jobs, dict):
        jobs = list(repo.jobs.values())
        return [j for j in jobs if not unit_id or j.unit_resource_id == unit_id]
    return []


async def check_unit_availability(
    repo: Any,
    unit_id: str,
    start_date: str,
    end_date: str,
    *,
    exclude_reservation_id: str | None = None,
    exclude_case_id: str | None = None,
) -> dict[str, Any]:
    """Check half-open occupancy [start_date, end_date) against reservations and active CalendarHolds."""
    reservations = await _get_unit_reservations(repo, unit_id)
    conflicting_reservations: list[dict[str, Any]] = []
    for res in reservations:
        if exclude_reservation_id and res.resource_id == exclude_reservation_id:
            continue
        if (res.lifecycle_state or "").lower() in INACTIVE_RESERVATION_STATES:
            continue
        if dates_overlap_half_open(start_date, end_date, res.arrival_date, res.departure_date):
            conflicting_reservations.append(
                {
                    "reservation_id": res.resource_id,
                    "arrival_date": res.arrival_date,
                    "departure_date": res.departure_date,
                    "lifecycle_state": res.lifecycle_state,
                }
            )

    holds = await _get_calendar_holds(repo, unit_id=unit_id)
    conflicting_holds: list[dict[str, Any]] = []
    for hold in holds:
        if hold.status != "active":
            continue
        if exclude_case_id and hold.case_id == exclude_case_id:
            continue
        if dates_overlap_half_open(start_date, end_date, hold.start_date, hold.end_date):
            conflicting_holds.append(
                {
                    "hold_id": hold.id,
                    "case_id": hold.case_id,
                    "start_date": hold.start_date,
                    "end_date": hold.end_date,
                    "status": hold.status,
                }
            )

    return {
        "unit_id": unit_id,
        "start_date": start_date,
        "end_date": end_date,
        "available": not conflicting_reservations and not conflicting_holds,
        "conflicting_reservations": conflicting_reservations,
        "conflicting_holds": conflicting_holds,
    }


async def find_replacement_units(
    repo: Any,
    start_date: str,
    end_date: str,
    *,
    city: str | None = None,
    number_of_guests: int = 1,
    infants: int = 0,
    pets: int = 0,
    exclude_unit_id: str | None = None,
    exclude_reservation_id: str | None = None,
    exclude_case_id: str | None = None,
) -> list[dict[str, Any]]:
    """Find candidate replacement units matching city, capacity, half-open dates, and active holds."""
    units = await _get_all_units(repo)
    norm_city = _normalize_city(city)
    candidates: list[dict[str, Any]] = []

    for unit in units:
        if exclude_unit_id and unit.resource_id == exclude_unit_id:
            continue
        if norm_city and _normalize_city(unit.city) != norm_city:
            continue

        cap_ok, cap_reasons = check_capacity(
            unit,
            number_of_guests=number_of_guests,
            infants=infants,
            pets=pets,
        )
        if not cap_ok:
            continue

        avail = await check_unit_availability(
            repo,
            unit.resource_id,
            start_date,
            end_date,
            exclude_reservation_id=exclude_reservation_id,
            exclude_case_id=exclude_case_id,
        )
        if not avail["available"]:
            continue

        out_of_order_amenities = [
            a.name
            for a in unit.amenities
            if (a.status or "").lower() in ("out_of_order", "broken", "unavailable")
        ]
        warnings: list[str] = []
        if out_of_order_amenities:
            warnings.append(f"Out-of-order amenities: {', '.join(out_of_order_amenities)}")

        candidates.append(
            {
                "unit_id": unit.resource_id,
                "name": unit.name,
                "city": unit.city,
                "property_name": unit.property_name,
                "building_name": unit.building_name,
                "bedrooms": unit.bedrooms,
                "max_occupancy": unit.max_occupancy,
                "max_infants_allowed": unit.max_infants_allowed,
                "max_pets_allowed": unit.max_pets_allowed,
                "avg_rating": unit.avg_rating,
                "out_of_order_amenities": out_of_order_amenities,
                "warnings": warnings,
                "capacity_headroom": unit.max_occupancy - number_of_guests,
            }
        )

    # Sort: clean amenities first, closest capacity fit, highest rating
    candidates.sort(
        key=lambda c: (
            len(c["out_of_order_amenities"]),
            c["capacity_headroom"],
            -(c["avg_rating"] or 0.0),
            c["unit_id"],
        )
    )
    return candidates


async def simulate_schedule_ripple(
    repo: Any,
    unit_id: str,
    target_date: str,
    *,
    new_checkout_time: str | None = None,
    new_checkin_time: str | None = None,
    travel_buffer_minutes: int = 30,
    cleaning_duration_minutes: int = 120,
) -> dict[str, Any]:
    """Simulate same-day turnover, cleaner shift bounds, and travel-buffer ripple."""
    target = parse_iso_date(target_date)
    target_iso = target.isoformat()

    unit = await _maybe_await(repo.get_unit(unit_id)) if hasattr(repo, "get_unit") else None
    city_key = _normalize_city(unit.city if unit else "berlin") or "berlin"
    shift_start_min, shift_end_min = CLEANER_SHIFT_WINDOWS.get(city_key, (9 * 60, 18 * 60))

    reservations = await _get_unit_reservations(repo, unit_id)
    departing: Reservation | None = None
    arriving: Reservation | None = None
    for res in reservations:
        if (res.lifecycle_state or "").lower() in INACTIVE_RESERVATION_STATES:
            continue
        if parse_iso_date(res.departure_date) == target:
            departing = res
        if parse_iso_date(res.arrival_date) == target:
            arriving = res

    checkout_min = parse_hhmm_minutes(
        new_checkout_time or (departing.check_out_time if departing else None),
        10 * 60,
    )
    next_checkin_min = parse_hhmm_minutes(
        new_checkin_time or (arriving.check_in_time if arriving else None),
        15 * 60,
    )

    all_jobs = await _get_jobs(repo)
    unit_day_jobs = [
        j
        for j in all_jobs
        if j.unit_resource_id == unit_id
        and j.scheduled_date
        and parse_iso_date(j.scheduled_date) == target
        and (j.status or "").lower() not in ("completed", "finished", "cancelled", "canceled")
    ]

    affected_jobs: list[dict[str, Any]] = []
    cleaner_conflicts: list[dict[str, Any]] = []
    warnings: list[str] = []

    earliest_clean_start = max(checkout_min, shift_start_min)
    projected_clean_end = earliest_clean_start + cleaning_duration_minutes

    same_day_arrival = arriving is not None
    feasible = True

    if same_day_arrival and projected_clean_end > next_checkin_min:
        feasible = False
        warnings.append(
            f"Same-day arrival ({arriving.resource_id} at {format_minutes_hhmm(next_checkin_min)}) "
            f"leaves insufficient turnover window for {cleaning_duration_minutes}m cleaning "
            f"(projected completion {format_minutes_hhmm(projected_clean_end)})."
        )

    if projected_clean_end > shift_end_min:
        feasible = False
        warnings.append(
            f"Projected cleaning end ({format_minutes_hhmm(projected_clean_end)}) exceeds cleaner shift end "
            f"({format_minutes_hhmm(shift_end_min)})."
        )

    # Check ripple across assigned cleaners' other jobs on target_date
    assigned_cleaners: set[str] = set()
    for job in unit_day_jobs:
        job_start = parse_hhmm_minutes(job.scheduled_time, 10 * 60)
        pushed = checkout_min > job_start
        affected_jobs.append(
            {
                "job_id": job.job_id,
                "name": job.name,
                "department": job.department,
                "original_time": job.scheduled_time or format_minutes_hhmm(job_start),
                "projected_start": format_minutes_hhmm(max(job_start, earliest_clean_start)),
                "projected_end": format_minutes_hhmm(
                    max(job_start, earliest_clean_start) + cleaning_duration_minutes
                ),
                "assignees": list(job.assignees),
                "shifted": pushed,
            }
        )
        for person in job.assignees:
            assigned_cleaners.add(person)

    if assigned_cleaners:
        for other_job in all_jobs:
            if other_job.unit_resource_id == unit_id:
                continue
            if not other_job.scheduled_date or parse_iso_date(other_job.scheduled_date) != target:
                continue
            if (other_job.status or "").lower() in ("completed", "finished", "cancelled", "canceled"):
                continue
            shared = assigned_cleaners.intersection(other_job.assignees)
            if not shared:
                continue
            other_start = parse_hhmm_minutes(other_job.scheduled_time, 13 * 60)
            if projected_clean_end + travel_buffer_minutes > other_start:
                feasible = False
                conflict = {
                    "cleaner": sorted(shared)[0],
                    "conflicting_job_id": other_job.job_id,
                    "conflicting_unit_id": other_job.unit_resource_id,
                    "conflicting_start": format_minutes_hhmm(other_start),
                    "required_ready_by": format_minutes_hhmm(projected_clean_end + travel_buffer_minutes),
                    "travel_buffer_minutes": travel_buffer_minutes,
                }
                cleaner_conflicts.append(conflict)
                warnings.append(
                    f"Cleaner {conflict['cleaner']} cannot reach job #{other_job.job_id} "
                    f"({other_job.unit_resource_id} at {conflict['conflicting_start']}) "
                    f"with {travel_buffer_minutes}m travel buffer."
                )

    # Calculate max safe checkout time
    latest_finish_cap = shift_end_min
    if same_day_arrival:
        latest_finish_cap = min(latest_finish_cap, next_checkin_min)
    for conflict in cleaner_conflicts:
        c_start = parse_hhmm_minutes(conflict["conflicting_start"], shift_end_min)
        latest_finish_cap = min(latest_finish_cap, c_start - travel_buffer_minutes)
    max_safe_checkout_min = latest_finish_cap - cleaning_duration_minutes
    max_safe_checkout_time = (
        format_minutes_hhmm(max_safe_checkout_min) if max_safe_checkout_min >= 8 * 60 else None
    )

    return {
        "unit_id": unit_id,
        "target_date": target_iso,
        "requested_checkout_time": format_minutes_hhmm(checkout_min),
        "feasible": feasible,
        "same_day_arrival": same_day_arrival,
        "departing_reservation_id": departing.resource_id if departing else None,
        "next_reservation_id": arriving.resource_id if arriving else None,
        "next_checkin_time": format_minutes_hhmm(next_checkin_min) if arriving else None,
        "cleaner_shift_window": f"{format_minutes_hhmm(shift_start_min)}-{format_minutes_hhmm(shift_end_min)}",
        "projected_cleaning_window": f"{format_minutes_hhmm(earliest_clean_start)}-{format_minutes_hhmm(projected_clean_end)}",
        "travel_buffer_minutes": travel_buffer_minutes,
        "max_safe_checkout_time": max_safe_checkout_time,
        "affected_jobs": affected_jobs,
        "cleaner_conflicts": cleaner_conflicts,
        "warnings": warnings,
    }
