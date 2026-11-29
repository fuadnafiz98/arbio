"""Read the persisted planner state for Operations."""

from datetime import datetime, timedelta
from typing import Any

from app.db.models import planning_runs
from app.planning.calendar import Calendar


def _row(calendar: Calendar, ticket_id: int) -> dict[str, Any]:
    work = calendar.work[ticket_id]
    job = calendar.tickets[ticket_id]
    place = calendar.places[job["unit_id"]]
    vendor = (
        calendar.vendors.get(int(job["owner_ref"]))
        if job["owner_type"] == "vendor" and str(job["owner_ref"]).isdigit()
        else None
    )
    worker = calendar.workers.get(job["worker_id"])
    starts = job["planned_at"] if vendor else None
    duration = timedelta(minutes=work["duration_minutes"])
    checkout = calendar.confirmation(job["unit_id"], work["departure_reservation_id"])
    vacancy = not calendar.occupied(work, calendar.now, calendar.now + duration, forecast=False)
    status = job["status"]
    if status == "proven":
        state = "complete"
    elif status == "done_claimed":
        state = "awaiting_proof"
    elif work["started_at"]:
        state = "in_progress"
    elif status in ("offered", "accepted", "cancelled"):
        state = status
    elif work["reason_code"] not in (None, "declined"):
        state = "blocked"
    else:
        state = "pending"
    return {
        "ticket_id": ticket_id,
        "unit_id": job["unit_id"],
        "unit_name": place.unit_name,
        "city": place.city,
        "building_id": place.building_id,
        "property_id": place.property_id,
        "reservation_id": job["reservation_id"],
        "arrival_reservation_id": work["arrival_reservation_id"],
        "departure_reservation_id": work["departure_reservation_id"],
        "kind": work["kind"],
        "title": job["title"],
        "status": state,
        "ticket_status": status,
        "window_start": work["window_start"],
        "window_end": work["window_end"],
        "planned_start": starts,
        "planned_end": starts + duration if starts else None,
        "duration_minutes": work["duration_minutes"],
        "started_at": work["started_at"],
        "proof_type": job["proof_type"],
        "offer_generation": job["offer_count"],
        "proof": job["proof"],
        "dependencies": job["depends_on"],
        "vendor_id": vendor["id"] if vendor else None,
        "vendor_name": vendor["name"] if vendor else None,
        "worker_id": worker["id"] if worker else None,
        "worker_name": worker["name"] if worker else None,
        "reason": work["reason"],
        "reason_code": work["reason_code"],
        "model": work["model"],
        "updated_at": work["updated_at"],
        "vacancy_confirmed": vacancy,
        "checkout_confirmed_at": checkout,
        "ready_at": job["updated_at"]
        if status == "proven" and work["kind"] == "prearrival"
        else None,
    }


async def projection(
    services: Any, unit_ids: list[str] | None = None, *, run_id: int | None = None
):
    now: datetime = services.now()
    async with services.db.tx() as tx:
        calendar = await Calendar.read(tx, now)
        query = tx.select(planning_runs)
        if unit_ids:
            query = query.where(planning_runs.c.unit_ids.overlap(unit_ids))
        runs = await tx.all(query.order_by(planning_runs.c.id.desc()).limit(20))
    items = [
        _row(calendar, tid)
        for tid, work in calendar.work.items()
        if tid in calendar.tickets
        and calendar.tickets[tid]["unit_id"] in calendar.places
        and (not unit_ids or work["unit_id"] in unit_ids)
    ]
    items.sort(key=lambda item: (item["window_end"], item["unit_name"], item["ticket_id"]))
    return {
        "as_of": now,
        "items": items,
        "runs": [
            {
                key: row[key]
                for key in ("id", "trigger", "unit_ids", "model", "status", "summary", "created_at")
            }
            for row in runs
        ],
        "run_id": run_id,
    }
