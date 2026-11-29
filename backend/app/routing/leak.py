"""Dispatch an in-house assessment for an active leak reported by a checked-in guest."""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from app.db.models import OPEN_TICKET_STATUSES, decisions, scheduled_tasks, tickets
from app.db.session import Row, Tx
from app.tickets import service as ticket_service

if TYPE_CHECKING:
    from app.planning.calendar import Calendar

LEAK_ASSESSMENT = "leak_assessment"
ACTIVE_LEAK = "active_water_leak"
ASSESSMENT_DURATION = timedelta(minutes=30)
ASSESSMENT_SKILL = "leak_assessment"
_WATER = r"\b(?:water|wasser)\b"
_MOVING = (
    r"\b(?:coming|seeping|pouring|flowing|running|leaking|spreading|"
    r"comes|seeps|pours|flows|runs|leaks|spreads|tritt|kommt|läuft|dringt|fließt)\b"
)
_INDOORS = r"\b(?:floor|ceiling|wall|bathroom|hallway|boden|decke|wand|bad|flur)\b"
_EXCLUDED = re.compile(
    r"\b(?:if|might|used to|yesterday|last week|stopped|no longer|not (?:coming|leaking|flowing)|"
    r"no (?:water|leak)|outside|outdoor|upstairs apartment|building main|"
    r"(?:shared|common|building) (?:hallway|corridor|stairs)|into (?:the )?floor drain|"
    r"falls|gestern|kein wasser|nicht mehr|draußen)\b",
    re.I,
)


def active_leak_excerpt(text: str) -> str | None:
    for sentence in re.split(r"(?<=[.!?])\s+|\n+", text):
        if (
            all(re.search(pattern, sentence, re.I) for pattern in (_WATER, _MOVING, _INDOORS))
            and not _EXCLUDED.search(sentence)
            and (
                re.search(
                    r"\b(?:from|through|under|into|onto|across|out of|aus|durch|unter|über)\b",
                    sentence,
                    re.I,
                )
                or re.search(r"\b(?:ceiling|wall|decke|wand)\b", sentence, re.I)
            )
        ):
            return sentence.strip()
    return None


def available_assessors(
    calendar: Calendar, unit_id: str, start: datetime, *, ticket_id: int = 0
) -> list[tuple[float, int, int, int, int]]:
    from app.planning.calendar import Assignment
    from app.vendors.match import distance_km

    end = start + ASSESSMENT_DURATION
    place = calendar.places[unit_id]
    scheduled = [slot for job in calendar.tickets.values() if (slot := calendar.assignment(job))]
    candidates = []
    for vendor, worker_id, lead_days in calendar.eligible(
        {"unit_id": unit_id, "declined_worker_ids": []},
        {"trade": "handyman", "skills": [ASSESSMENT_SKILL], "excluded_vendor_ids": [], "brief": {}},
    ):
        if not (vendor["internal"] and worker_id and lead_days == 0):
            continue
        worker = calendar.workers[worker_id]
        if ASSESSMENT_SKILL not in worker["skills"]:
            continue
        vendor_id = vendor["id"]
        if not any(
            shift.start <= start and shift.end >= end and not shift.callout_eur
            for shift in calendar.shifts(vendor_id, worker_id, start, end)
        ):
            continue
        available, travel, booked = calendar.fits(
            Assignment(ticket_id, unit_id, vendor_id, worker_id, start, end), scheduled
        )
        if available:
            base = (worker["base_lat"], worker["base_lon"])
            if None in base:
                base = (vendor["base_lat"], vendor["base_lon"])
            distance = distance_km((place.lat, place.lon), base)
            candidates.append(
                (
                    distance if distance is not None else float("inf"),
                    travel,
                    booked,
                    worker_id,
                    vendor_id,
                )
            )
    return candidates


async def dispatch_assessment(tx: Tx, services: Any, case: Row, need: Row, event: Row) -> None:
    from app.agent.session import ensure
    from app.planning.calendar import Calendar
    from app.planning.demand import OCCUPIED, at
    from app.planning.service import lock_calendar

    now = services.now()
    unit_id = case["unit_id"]
    goal_key = f"unit:{unit_id}:{ACTIVE_LEAK}:assessment:{case['reservation_id']}"
    await lock_calendar(tx)
    existing = await tx.first(
        tx.select(
            tickets,
            tickets.c.kind == LEAK_ASSESSMENT,
            tickets.c.goal_key == goal_key,
            tickets.c.status.in_(OPEN_TICKET_STATUSES),
        )
    )
    if existing:
        await ticket_service.link(tx, existing["id"], "need", need["id"])
        await ticket_service.link(tx, existing["id"], "case", case["id"])
        return

    calendar = await Calendar.read(tx, now)
    timezone = calendar.timezone[unit_id]
    if calendar.vacancy_proven(unit_id, case["reservation_id"]) or not any(
        stay["resource_id"] == case["reservation_id"]
        and stay["lifecycle_state"] in OCCUPIED
        and at(stay, "arrival", timezone) <= now < at(stay, "departure", timezone)
        for stay in calendar.stays[unit_id]
    ):
        return
    candidates = available_assessors(calendar, unit_id, now)
    if not candidates:
        return

    _, _, _, worker_id, vendor_id = min(candidates)
    answer_by = now + timedelta(minutes=10)
    job, _ = await ticket_service.create(
        tx,
        services,
        type="job",
        kind=LEAK_ASSESSMENT,
        title="Assess the active water leak",
        owner_type="vendor",
        owner_ref=str(vendor_id),
        worker_id=worker_id,
        trade="handyman",
        skills=[ASSESSMENT_SKILL],
        case_id=case["id"],
        need_id=need["id"],
        unit_id=unit_id,
        reservation_id=case["reservation_id"],
        planned_at=now,
        answer_by=answer_by,
        goal_key=goal_key,
        proof_type="photo",
        budget_ceiling_eur=0,
        brief={
            "notes": "Inspect the leak. Meet the guest and enter only with their permission. "
            "Submit findings and a written quote for any paid repair. No paid work is authorized.",
            "quote_required": True,
        },
        vendor_reason="Available in-house technician qualified for leak assessment",
    )
    session = await ensure(tx, "case", case["id"])
    await tx.insert(
        scheduled_tasks,
        {
            "name": f"Check leak assessment offer {job['id']}",
            "handler": "wake_session",
            "params": {"session_id": session["id"], "case_id": case["id"], "ticket_id": job["id"]},
            "schedule_kind": "once",
            "schedule_value": answer_by.isoformat(),
            "next_run_at": answer_by,
            "case_id": case["id"],
            "created_by": "agent",
            "max_runs": 1,
        },
    )
    await tx.insert(
        decisions,
        {
            "session_id": session["id"],
            "event_id": event["id"],
            "case_id": case["id"],
            "actor": "agent",
            "tool": "dispatch_leak_assessment",
            "decided": "Offered a no-cost leak assessment to the selected technician",
            "lane": "constrained",
            "rule_ids": [],
            "verdict": "done",
            "level": "allow",
            "result": {"ticket_id": job["id"], "worker_id": worker_id, "vendor_id": vendor_id},
            "at": now,
        },
    )
