"""``promises_due``: an open promise within 15 minutes of its time with no update sent
to the guest since it was made (plan section 21). Wakes the case once per promise."""

from datetime import timedelta
from typing import Any

import sqlalchemy as sa

from app.cases.service import ensure_case
from app.db.models import conversations, messages, promises, reservations
from app.scheduler.handlers.base import BERLIN, add_finding, emit_finding, iso, result, unit_rows

LEAD = timedelta(minutes=15)


async def run(services: Any, task: Any) -> dict[str, Any]:
    now = services.now()
    events = found = 0
    async with services.db.tx() as tx:
        due = await tx.all(
            tx.select(
                promises,
                promises.c.status == "open",
                promises.c.due_at.isnot(None),
                promises.c.due_at <= now + LEAD,
            ).order_by(promises.c.due_at, promises.c.id)
        )
        if not due:
            return result()
        units = await unit_rows(tx)
        for p in due:
            if await _updated_since(tx, p):
                continue
            case_id = p["case_id"]
            rsv = await tx.get(reservations, p["reservation_id"]) if p["reservation_id"] else None
            if case_id is None and rsv is not None:
                case, _ = await ensure_case(tx, services, reservation_id=rsv["resource_id"])
                case_id = case["id"]
                await tx.set(promises, p["id"], case_id=case_id)
            unit = units.get(rsv["unit_id"]) if rsv else None
            when = p["due_at"].astimezone(BERLIN)
            late = "overdue since" if p["due_at"] <= now else "due at"
            finding = await add_finding(
                tx,
                services,
                task,
                check="promises_due",
                dedupe_key=f"promises_due:{p['id']}",
                summary=(
                    f"Promise to {(rsv['guest_name'] if rsv else None) or p['to_whom']} "
                    f"{late} {when:%a %d %b %H:%M} with no update sent: “{p['text'][:140]}”"
                ),
                subject_ref=f"promise:{p['id']}",
                proof=[f"promise:{p['id']}"] + ([p["source_ref"]] if p["source_ref"] else []),
                affected_stays=[rsv["resource_id"]] if rsv else [],
                deadline_at=p["due_at"],
                city=unit["city"] if unit else None,
                property_id=unit["property_id"] if unit else None,
                severity=75,
                case_id=case_id,
            )
            if finding is None:
                continue
            found += 1
            refs = {
                "promise_id": p["id"],
                "case_id": case_id,
                "due_at": iso(p["due_at"]),
                "reservation_id": rsv["resource_id"] if rsv else None,
            }
            events += await emit_finding(tx, services, finding, refs)
    return result(events, found)


async def _updated_since(tx: Any, promise: Any) -> bool:
    """A message by a person or the agent to this case or stay after the promise."""
    where = []
    if promise["case_id"]:
        where.append(messages.c.case_id == promise["case_id"])
    if promise["reservation_id"]:
        convs = sa.select(conversations.c.id).where(
            conversations.c.organisation_id == tx.org,
            conversations.c.reservation_id == promise["reservation_id"],
        )
        where.append(messages.c.conversation_id.in_(convs))
    if not where:
        return False
    return (
        await tx.count(
            messages,
            sa.or_(*where),
            messages.c.direction == "out",
            messages.c.sender_type.in_(("staff", "agent")),
            messages.c.at > promise["created_at"],
        )
        > 0
    )
