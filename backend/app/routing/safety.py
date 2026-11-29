"""Route guest safety reports to staff before an agent turn starts."""

from datetime import datetime
from typing import Any

from app.agent.handover import hand_over
from app.agent.session import ensure
from app.cases.service import first_reply_due
from app.db.models import cases, decisions, impacts, needs, reservations, units
from app.db.session import Row, Tx
from app.faults import service as fault_service
from app.ingest.goal_keys import thing_of
from app.routing.danger import screen_danger
from app.scheduler.handlers.base import LIVE, departure_at
from app.tickets.service import create
from app.timeutil import local_date


async def _record_mould_fault(
    tx: Tx, services: Any, case: Row, event_id: int, due_at: datetime
) -> None:
    unit = await tx.first(
        tx.select(units, units.c.resource_id == case["unit_id"]).with_for_update()
    )
    if unit is None:
        return
    unit_id = unit["resource_id"]
    team = (
        "property_management_at" if unit["city"] in ("Wien", "Vienna") else "property_management_de"
    )
    fault, _ = await fault_service.open_fault(
        tx,
        services,
        kind="fault",
        scope="unit",
        scope_id=unit_id,
        title="Reported mould in the flat",
        symptom="A guest reported mould. Verify the affected areas and habitability.",
        family="mould",
        owner_party="arbio",
        owner_team=team,
        source_ref=f"event:{event_id}",
        goal_key=f"mould:{unit_id}",
    )
    if rid := case["reservation_id"]:
        if not await fault_service.add_impact(tx, fault["id"], rid, case["id"], "confirmed"):
            await tx.execute(
                tx.update(impacts, impacts.c.fault_id == fault["id"], impacts.c.reservation_id == rid)
                .values(case_id=case["id"], state="confirmed")
            )
    await tx.execute(
        tx.update(
            needs,
            needs.c.case_id == case["id"],
            needs.c.hypothesis == "mould",
            needs.c.status == "open",
        ).values(fault_id=fault["id"])
    )
    now = services.now()
    future_bookings = await tx.all(
        tx.select(
            reservations,
            reservations.c.unit_id == unit_id,
            reservations.c.resource_id != case["reservation_id"],
            reservations.c.lifecycle_state.in_(LIVE),
            reservations.c.departure_date >= local_date(now),
        ).order_by(reservations.c.arrival_date, reservations.c.resource_id)
    )
    for stay in future_bookings:
        if departure_at(stay) > now:
            await fault_service.add_impact(tx, fault["id"], stay["resource_id"], None)
    await create(
        tx,
        services,
        type="handover",
        kind="habitability_review",
        title="Review mould report and affected stays",
        owner_type="team",
        owner_ref=team,
        fault_id=fault["id"],
        unit_id=unit_id,
        due_at=due_at,
        goal_key=f"habitability-review:fault:{fault['id']}",
        brief={
            "body": "Verify affected areas and assess safe accommodation with Guest Communication."
        },
    )


async def apply_guest_safety(
    tx: Tx,
    services: Any,
    case: Row,
    event: Row,
    text: str,
    flags: list[str],
    *,
    batch_event_ids: tuple[int, ...] = (),
) -> Row:
    if not {"danger", "health"} & set(flags):
        return case
    session = await ensure(tx, "case", case["id"])
    if "danger" in flags:
        return await screen_danger(
            tx,
            services,
            case,
            text,
            event_id=event["id"],
            batch_event_ids=batch_event_ids,
            session_id=session["id"],
        )

    if case["last_guest_message_at"]:
        health_due = first_reply_due(services, "critical", case["last_guest_message_at"])
        due_at = min(case["first_reply_due_at"] or health_due, health_due)
        case = await tx.set(cases, case["id"], first_reply_due_at=due_at)
        assert case is not None
    else:
        due_at = services.now()
    case = await hand_over(tx, services, case, "Guest reported a health concern", due_at=due_at)
    if case["unit_id"] and thing_of(text) == "mould":
        await _record_mould_fault(tx, services, case, event["id"], due_at)

    if not await tx.first(
        tx.select(
            decisions, decisions.c.event_id == event["id"], decisions.c.tool == "health_screen"
        )
    ):
        await tx.insert(
            decisions,
            {
                "session_id": session["id"],
                "event_id": event["id"],
                "case_id": case["id"],
                "actor": "system",
                "tool": "health_screen",
                "decided": "Health report handed to Guest Communication",
                "verdict": "done",
                "level": "allow",
                "at": services.now(),
            },
        )
    return case
