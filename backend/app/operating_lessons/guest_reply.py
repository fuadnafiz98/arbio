"""Keep assignment and visit updates tied to the recorded work."""

from datetime import datetime, time

from app.db.models import OPEN_TICKET_STATUSES, needs, tickets, vendors
from app.db.session import Row, Tx
from app.operating_lessons.routing import LOCK_WORK, REVIEW_KINDS
from app.replies.brief import Brief, BriefPromise, Point
from app.tickets.decisions import repair_authorized
from app.tickets.proof import jobs_for_need, repair_work_proven
from app.timeutil import to_local, tz_for_unit

_ACTION_POINTS = {
    "cleaner_coming",
    "lock_review_pending",
    "person_coming",
    "repair_authorized",
    "repair_estimate_requested",
    "repair_work_reported",
    "vendor_booked",
    "vendor_completed",
    "vendor_requested",
    "work_review_pending",
}
_REVIEW_POINTS = {"lock_review_pending", "work_review_pending"}


def _matches_time(value: object, planned: datetime, timezone: str) -> bool:
    if not isinstance(value, str):
        return False
    try:
        proposed = datetime.fromisoformat(value)
    except ValueError:
        try:
            return time.fromisoformat(value) == to_local(planned, timezone).time()
        except ValueError:
            return False
    return proposed.tzinfo is not None and proposed == planned


async def _grounded_action(
    tx: Tx, case: Row, point: Point, need: Row, handover: Row | None
) -> bool:
    lock_work = need["hypothesis"] in LOCK_WORK
    if point.key in _REVIEW_POINTS:
        expected = "lock_review_pending" if lock_work else "work_review_pending"
        return point.key == expected and handover is not None

    jobs = await jobs_for_need(tx, need)
    if point.key in ("vendor_completed", "repair_work_reported"):
        return repair_work_proven(jobs)

    if lock_work and point.key == "person_coming" and handover and handover["status"] == "accepted":
        when = handover["planned_at"]
        if when and point.params.get("who") == handover["accepted_by"]:
            timezone = await tz_for_unit(tx, case["unit_id"])
            if _matches_time(point.params.get("eta"), when, timezone):
                return True

    for job in jobs:
        if job["owner_type"] != "vendor" or job["status"] not in OPEN_TICKET_STATUSES:
            continue
        vendor = (
            await tx.get(vendors, int(job["owner_ref"])) if job["owner_ref"].isdigit() else None
        )
        if vendor is None:
            continue
        if point.key == "cleaner_coming":
            if job["trade"] != "cleaning":
                continue
        elif vendor["name"] != point.params.get("who"):
            continue
        if point.key == "repair_estimate_requested":
            if job["kind"] == "quote_request":
                return True
        elif point.key == "repair_authorized":
            if repair_authorized(job):
                return True
        elif point.key == "vendor_requested":
            if lock_work or repair_authorized(job):
                return True
        elif job["status"] == "accepted" and job["planned_at"] and repair_authorized(job):
            timezone = await tz_for_unit(tx, case["unit_id"])
            if _matches_time(
                point.params.get("eta" if point.key == "person_coming" else "when"),
                job["planned_at"],
                timezone,
            ):
                return True
    return False


async def ground_assignment_update(tx: Tx, case: Row | None, brief: Brief) -> Brief:
    if (
        case is None
        or brief.audience != "guest"
        or not any(point.key in _ACTION_POINTS for point in brief.points)
    ):
        return brief
    mentioned = set(brief.need_ids) | {point.need_id for point in brief.points if point.need_id}
    case_needs = await tx.all(tx.select(needs, needs.c.case_id == case["id"]))
    matters = [need for need in case_needs if need["id"] in mentioned] if mentioned else case_needs
    routed_needs = {
        need["id"]: need
        for need in matters
        if need["hypothesis"] in LOCK_WORK or need["assignment_identity"]
    }
    if not routed_needs:
        return brief
    routed_only = len(routed_needs) == len(matters)
    lock_only = routed_only and all(need["hypothesis"] in LOCK_WORK for need in matters)
    handovers = await tx.all(
        tx.select(
            tickets,
            tickets.c.case_id == case["id"],
            tickets.c.kind.in_(REVIEW_KINDS),
            tickets.c.need_id.in_(routed_needs),
            tickets.c.status.in_(OPEN_TICKET_STATUSES),
        ).order_by(tickets.c.id.desc())
    )
    handover_by_need = {ticket["need_id"]: ticket for ticket in reversed(handovers)}
    dropped = []
    corrected = set()
    for point in brief.points:
        if point.key not in _ACTION_POINTS:
            continue
        if point.need_id in routed_needs:
            candidates = (point.need_id,)
        elif point.need_id is None and routed_only:
            candidates = tuple(routed_needs)
        else:
            continue
        for need_id in candidates:
            if await _grounded_action(
                tx, case, point, routed_needs[need_id], handover_by_need.get(need_id)
            ):
                break
        else:
            dropped.append(point)
            corrected.update(candidates)
    if not dropped:
        return brief

    points = [point for point in brief.points if point not in dropped]
    for need_id in sorted(corrected):
        handover = handover_by_need.get(need_id)
        prefix = "lock" if routed_needs[need_id]["hypothesis"] in LOCK_WORK else "work"
        points.append(
            Point(
                key=f"{prefix}_{'review_pending' if handover else 'report_received'}",
                need_id=need_id,
                source=f"ticket:{handover['id']}" if handover else None,
            )
        )
    promise_text = (
        "Send an update about the lock problem"
        if lock_only
        else "Send an update about the reported problems"
    )
    promises = [
        BriefPromise(text=promise_text, due_at=due_at)
        for due_at in dict.fromkeys(promise.due_at for promise in brief.promises)
    ]
    values = {"points": points, "promises": promises}
    if routed_only and not any(point.key in _ACTION_POINTS - _REVIEW_POINTS for point in points):
        ungrounded_names = {
            point.params["who"]
            for point in dropped
            if isinstance(point.params.get("who"), str) and point.params["who"]
        }
        values.update(
            allowed_values=[],
            must_not_say=list(dict.fromkeys([*brief.must_not_say, *sorted(ungrounded_names)])),
        )
    return brief.model_copy(update=values)
