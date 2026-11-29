"""Route guest safety reports to staff before an agent turn starts."""

import re
from datetime import datetime, timedelta
from typing import Any

from app.agent.handover import hand_over
from app.agent.session import ensure
from app.cases.service import first_reply_due, update_every
from app.db.models import cases, decisions, impacts, needs, reservations, units
from app.db.session import Row, Tx
from app.faults import service as fault_service
from app.ingest.goal_keys import thing_of
from app.messages.store import conversation_for, send_outbound
from app.replies.templates import render_health_handover
from app.routing.danger import screen_danger
from app.scheduler.handlers.base import LIVE, departure_at
from app.tickets.service import create
from app.timeutil import local_date, tz_for_unit

BED_BUGS = re.compile(r"bed ?bugs?|bettwanze|wanzen|punaises? de lit|cimici", re.I)

# What each unit fault records. The symptom never carries the guest's health details.
MOULD_FAULT = {
    "family": "mould",
    "title": "Reported mould in the flat",
    "symptom": "A guest reported mould. Verify the affected areas and habitability.",
    "thing": "mould",
    "review_title": "Review mould report and affected stays",
}
BED_BUG_FAULT = {
    "family": "bed_bugs",
    "title": "Suspected bed bugs in the flat",
    "symptom": "A guest reported suspected bed bugs. Pest control must inspect before the next clean or stay.",
    "thing": "pests",
    "review_title": "Review suspected bed bugs and affected stays",
}


async def _record_unit_fault(
    tx: Tx,
    services: Any,
    case: Row,
    event_id: int,
    due_at: datetime,
    *,
    family: str,
    title: str,
    symptom: str,
    thing: str,
    review_title: str,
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
        title=title,
        symptom=symptom,
        family=family,
        owner_party="arbio",
        owner_team=team,
        source_ref=f"event:{event_id}",
        goal_key=f"{family}:{unit_id}",
    )
    if rid := case["reservation_id"]:
        if not await fault_service.add_impact(tx, fault["id"], rid, case["id"], "confirmed"):
            await tx.execute(
                tx.update(
                    impacts, impacts.c.fault_id == fault["id"], impacts.c.reservation_id == rid
                ).values(case_id=case["id"], state="confirmed")
            )
    await tx.execute(
        tx.update(
            needs,
            needs.c.case_id == case["id"],
            needs.c.hypothesis == thing,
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
        title=review_title,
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


async def _send_health_receipt(tx: Tx, services: Any, case: Row, event: Row) -> Row:
    """Tell the guest a person takes over and by when. Not the reply the person owes."""
    now = services.now()
    reply_by = now + timedelta(minutes=update_every(services, "critical") or 10)
    conv = await conversation_for(
        tx, reservation_id=case["reservation_id"], counterpart_ref=case["sender_ref"]
    )
    from app.messages.acknowledgment import ACKNOWLEDGMENT

    lang = case["language"] or "en"
    await send_outbound(
        tx,
        services,
        conversation=conv,
        text=render_health_handover(
            lang, reply_by=reply_by, tz_name=await tz_for_unit(tx, case["unit_id"])
        ),
        sender_type="agent",
        sender_name="Arbio assistant (automated)",
        source="engine",
        at=now,
        language=lang,
        case_id=case["id"],
        category=ACKNOWLEDGMENT,
        priority="urgent",
        event_id=event["id"],
        idem_key=f"health-receipt:{case['id']}:{event['id']}",
    )
    due = case["next_update_due_at"]
    row = await tx.set(
        cases, case["id"], next_update_due_at=min(due, reply_by) if due else reply_by
    )
    assert row is not None
    return row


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
    if (
        case["unit_id"]
        and BED_BUGS.search(text)
        and not await fault_service.find_open(tx, scope_id=case["unit_id"], family="pest_control")
    ):
        # Bed bugs block the unit with or without a health word in the message.
        due = case["first_reply_due_at"] or services.now()
        await _record_unit_fault(tx, services, case, event["id"], due, **BED_BUG_FAULT)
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
    # A guest whose case the agent led hears at once that a person takes over. Only when
    # someone drafts for guests: with the policy off and no model, nothing goes out.
    if (
        event["kind"] == "guest_message"
        and case["mode"] == "agent"
        and case["reservation_id"]
        and (services.settings.offline_policy or services.llm.tiers_from(1))
    ):
        case = await _send_health_receipt(tx, services, case, event)
    case = await hand_over(tx, services, case, "Guest reported a health concern", due_at=due_at)
    if case["unit_id"] and thing_of(text) == "mould":
        await _record_unit_fault(tx, services, case, event["id"], due_at, **MOULD_FAULT)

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
