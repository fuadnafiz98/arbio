"""Case records: mode, deadlines, closing rules (plan sections 5, 7 and 20)."""

import json
from datetime import datetime, time, timedelta
from typing import Any

from app.db.models import cases, needs, promises, reservations
from app.db.session import Row, Tx
from app.events.stream import Audience
from app.operating_lessons.identity import CLASSIFICATION_REQUIRED
from app.timeutil import DEFAULT_ZONE as BERLIN

PRIORITY_RANK = {
    "critical": 10,
    "urgent": 20,
    "during_stay": 30,
    "high": 30,
    "before_arrival": 40,
    "normal": 50,
    "after_stay": 60,
    "low": 70,
}
_RESPONSE: dict[str, Any] | None = None


def response_times(services: Any) -> dict[str, Any]:
    global _RESPONSE
    if _RESPONSE is None:
        _RESPONSE = json.loads((services.settings.config_path / "response_times.json").read_text())
    return _RESPONSE


async def open_case_for(tx: Tx, reservation_id: str) -> Row | None:
    return await tx.first(
        tx.select(
            cases, cases.c.reservation_id == reservation_id, cases.c.status == "open"
        ).order_by(cases.c.id)
    )


async def ensure_case(
    tx: Tx,
    services: Any,
    *,
    reservation_id: str | None,
    sender_ref: str | None = None,
    sender_type: str = "guest",
    title: str | None = None,
) -> tuple[Row, bool]:
    if reservation_id:
        existing = await open_case_for(tx, reservation_id)
        if existing:
            return existing, False
    elif sender_ref:
        existing = await tx.first(
            tx.select(
                cases,
                cases.c.sender_ref == sender_ref,
                cases.c.reservation_id.is_(None),
                cases.c.status == "open",
            )
        )
        if existing:
            return existing, False
    rsv = await tx.get(reservations, reservation_id) if reservation_id else None
    now = services.now()
    row = await tx.insert(
        cases,
        {
            "reservation_id": reservation_id,
            "sender_ref": sender_ref or reservation_id,
            "sender_type": sender_type,
            "unit_id": rsv["unit_id"] if rsv else None,
            "language": rsv["language"] if rsv else None,
            "title": title or (rsv["guest_name"] if rsv else sender_ref),
            "created_at": now,
            "updated_at": now,
        },
    )
    from app.agent.session import ensure

    await ensure(tx, "case", row["id"])
    services.bus.publish("case.updated", row["id"], "case opened", now, Audience())
    return row, True


def stay_phase(rsv: Row | None, now: datetime) -> str:
    if rsv is None:
        return "during_stay"
    today = now.astimezone(BERLIN).date()
    if today < rsv["arrival_date"]:
        return "before_arrival"
    if today > rsv["departure_date"]:
        return "after_stay"
    return "during_stay"


def first_reply_due(services: Any, priority: str, received: datetime) -> datetime:
    cfg = (
        response_times(services)["priorities"].get(priority)
        or response_times(services)["priorities"]["during_stay"]
    )
    due = received + timedelta(minutes=cfg["first_reply_minutes"])
    if cfg.get("any_hour"):
        return due
    local = due.astimezone(BERLIN)
    start = time.fromisoformat(response_times(services)["shift_hours"]["from"])
    end = time.fromisoformat(response_times(services)["shift_hours"]["to"])
    if priority == "before_arrival" and not (start <= local.time() < end):
        day = local.date() if local.time() < start else local.date() + timedelta(days=1)
        return datetime.combine(
            day, time.fromisoformat(cfg.get("outside_shift_reply_at", "07:00")), BERLIN
        )
    if priority == "after_stay":
        wh = cfg["working_hours"]
        cur = received.astimezone(BERLIN)
        remaining = timedelta(minutes=cfg["first_reply_minutes"])
        w_from, w_to = time.fromisoformat(wh["from"]), time.fromisoformat(wh["to"])
        for _ in range(14 * 24):
            if cur.isoweekday() in wh["weekdays"] and w_from <= cur.time() < w_to:
                end_today = datetime.combine(cur.date(), w_to, BERLIN)
                step = min(remaining, end_today - cur)
                cur += step
                remaining -= step
                if remaining <= timedelta(0):
                    return cur
            else:
                nxt = cur + timedelta(hours=1)
                cur = nxt.replace(minute=0, second=0, microsecond=0)
        return cur
    return due


def update_every(services: Any, priority: str) -> int | None:
    cfg = response_times(services)["priorities"].get(priority) or {}
    return cfg.get("update_every_minutes")


async def note_guest_message(tx: Tx, services: Any, case: Row, at: datetime, priority: str) -> Row:
    due = first_reply_due(services, priority, at)
    current = case["first_reply_due_at"]
    owed = case["last_reply_at"] is None or (
        case["last_guest_message_at"] and case["last_reply_at"] < case["last_guest_message_at"]
    )
    values: dict[str, Any] = {"last_guest_message_at": at, "updated_at": services.now()}
    if not owed or current is None or due < current:
        values["first_reply_due_at"] = due
    row = await tx.set(cases, case["id"], **values)
    assert row is not None
    return row


async def note_reply(
    tx: Tx, services: Any, case_id: int, at: datetime, next_update_at: datetime | None
) -> None:
    await tx.set(
        cases,
        case_id,
        last_reply_at=at,
        first_reply_due_at=None,
        next_update_due_at=next_update_at,
        overdue=False,
        updated_at=services.now(),
    )


async def set_priority(tx: Tx, case: Row, priority: str) -> Row:
    rank = PRIORITY_RANK.get(priority, 50)
    if rank >= case["priority_rank"] and case["priority"] != "normal":
        return case
    row = await tx.set(cases, case["id"], priority=priority, priority_rank=rank)
    assert row is not None
    return row


async def can_close(tx: Tx, case_id: int) -> tuple[bool, list[str]]:
    """Closing rules (section 5): all needs closed, guest told, no open promise or ticket."""
    from app.tickets.service import open_tickets_for

    reasons = []
    open_needs = await tx.count(
        needs, needs.c.case_id == case_id, needs.c.status.in_(("open", CLASSIFICATION_REQUIRED))
    )
    if open_needs:
        reasons.append(f"{open_needs} open needs")
    open_promises = await tx.count(
        promises, promises.c.case_id == case_id, promises.c.status == "open"
    )
    if open_promises:
        reasons.append(f"{open_promises} open promises")
    if await open_tickets_for(tx, case_id=case_id):
        reasons.append("open tickets")
    case = await tx.get(cases, case_id)
    if (
        case
        and case["last_guest_message_at"]
        and (case["last_reply_at"] is None or case["last_reply_at"] < case["last_guest_message_at"])
    ):
        reasons.append("guest not answered")
    return (not reasons), reasons


async def try_close(tx: Tx, services: Any, case_id: int) -> bool:
    ok, _ = await can_close(tx, case_id)
    if ok:
        from app.gate.coordinator import release_for_case
        from app.scheduler.handlers import end_tasks_for

        await tx.set(
            cases, case_id, status="closed", closed_at=services.now(), updated_at=services.now()
        )
        await end_tasks_for(tx, case_id=case_id, reason="case closed")
        await release_for_case(tx, services, case_id)
        services.bus.publish("case.updated", case_id, "case closed", services.now(), Audience())
    return ok
