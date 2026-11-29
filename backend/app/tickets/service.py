"""Creating, assigning, accepting, reporting and proving tickets (plan sections 5 and 17).

Whatever a stakeholder does to a ticket comes back to the agent as a ``ticket_update``
event in the parent session and in every session linked through ``ticket_links``, so
a changed estimate reaches each affected guest.
"""

from datetime import datetime
from typing import Any

import sqlalchemy as sa

from app.db.models import OPEN_TICKET_STATUSES, ticket_links, ticket_updates, tickets
from app.db.session import Row, Tx
from app.events.envelope import internal
from app.events.queue import enqueue
from app.events.stream import Audience

ALLOWED = {
    "open": {
        "offered",
        "accepted",
        "on_hold",
        "cancelled",
        "decided",
        "expired",
        "declined",
        "done_claimed",
    },
    "offered": {"accepted", "open", "expired", "cancelled", "on_hold", "declined"},
    "accepted": {"accepted", "blocked", "done_claimed", "cancelled", "on_hold", "open"},
    "blocked": {"accepted", "blocked", "done_claimed", "cancelled", "on_hold"},
    "on_hold": {"open", "offered", "accepted", "cancelled"},
    "done_claimed": {"proven", "accepted", "cancelled"},
    "proven": {"accepted"},  # reopened
    "declined": {"open", "offered"},
    "decided": set(),
    "expired": {"open", "offered"},
    "cancelled": set(),
}


class TicketError(Exception):
    def __init__(self, code: str, message: str, status: int = 409):
        super().__init__(message)
        self.code = code
        self.status = status


def is_open(row: Row) -> bool:
    return row["status"] in OPEN_TICKET_STATUSES


async def by_goal_key(tx: Tx, goal_key: str) -> Row | None:
    return await tx.first(
        tx.select(
            tickets, tickets.c.goal_key == goal_key, tickets.c.status.in_(OPEN_TICKET_STATUSES)
        )
    )


async def link(tx: Tx, ticket_id: int, subject_type: str, subject_id: int) -> None:
    await tx.execute(
        sa.dialects.postgresql.insert(ticket_links)
        .values(
            organisation_id=tx.org,
            ticket_id=ticket_id,
            subject_type=subject_type,
            subject_id=subject_id,
        )
        .on_conflict_do_nothing(constraint="uq_ticket_links")
    )


async def links(tx: Tx, ticket_id: int) -> list[Row]:
    return await tx.all(tx.select(ticket_links, ticket_links.c.ticket_id == ticket_id))


async def create(
    tx: Tx,
    services: Any,
    *,
    type: str,
    title: str,
    owner_type: str,
    owner_ref: str,
    case_id: int | None = None,
    fault_id: int | None = None,
    need_id: int | None = None,
    unit_id: str | None = None,
    reservation_id: str | None = None,
    brief: dict[str, Any] | None = None,
    brief_language: str | None = None,
    trade: str | None = None,
    skills: list[str] | None = None,
    worker_id: int | None = None,
    vendor_reason: str | None = None,
    candidates: list[dict[str, Any]] | None = None,
    answer_by: datetime | None = None,
    due_at: datetime | None = None,
    planned_at: datetime | None = None,
    depends_on: list[int] | None = None,
    goal_key: str | None = None,
    proof_type: str | None = None,
    budget_ceiling_eur: float | None = None,
    kind: str | None = None,
    decision: dict[str, Any] | None = None,
    decide_by: datetime | None = None,
    case_ids: list[int] | None = None,
    status: str | None = None,
    source: str = "engine",
) -> tuple[Row, bool]:
    """Returns (ticket, created). A goal key with an open ticket links instead of creating."""
    if goal_key:
        existing = await by_goal_key(tx, goal_key)
        if existing:
            for subject_type, sid in (("need", need_id), ("fault", fault_id), ("case", case_id)):
                if sid:
                    await link(tx, existing["id"], subject_type, sid)
            from app.ranking.score import rank_ticket

            await rank_ticket(tx, services, existing["id"])
            return existing, False
    if status is None:
        status = "offered" if owner_type == "vendor" else "open"
    now = services.now()
    row = await tx.insert(
        tickets,
        {
            "type": type,
            "kind": kind,
            "parent_type": "fault" if fault_id and not case_id else ("case" if case_id else None),
            "parent_id": case_id or fault_id,
            "case_id": case_id,
            "fault_id": fault_id,
            "need_id": need_id,
            "unit_id": unit_id,
            "reservation_id": reservation_id,
            "title": title,
            "brief": brief or {},
            "brief_language": brief_language,
            "owner_type": owner_type,
            "owner_ref": owner_ref,
            "trade": trade,
            "skills": skills or [],
            "worker_id": worker_id,
            "vendor_reason": vendor_reason,
            "candidates": candidates or [],
            "answer_by": answer_by,
            "offer_count": 1 if status == "offered" else 0,
            "due_at": due_at,
            "planned_at": planned_at,
            "depends_on": depends_on or [],
            "goal_key": goal_key,
            "proof_type": proof_type,
            "budget_ceiling_eur": budget_ceiling_eur,
            "decision": decision,
            "decide_by": decide_by,
            "case_ids": case_ids or ([case_id] if case_id else []),
            "status": status,
            "source": source,
            "created_at": now,
            "updated_at": now,
        },
    )
    for subject_type, sid in (("need", need_id), ("fault", fault_id), ("case", case_id)):
        if sid:
            await link(tx, row["id"], subject_type, sid)
    for cid in case_ids or []:
        await link(tx, row["id"], "case", cid)
    from app.ranking.score import rank_ticket

    await rank_ticket(tx, services, row["id"])
    row = await tx.get(tickets, row["id"]) or row
    tx.after_commit(lambda: publish(services, row, "created"))
    return row, True


def audience_for(row: Row) -> Audience:
    vendor_ids: tuple[int, ...] = ()
    if row["owner_type"] == "vendor" and str(row["owner_ref"]).isdigit():
        vendor_ids = (int(row["owner_ref"]),)
    rsv = (row["reservation_id"],) if row["owner_type"] == "guest" and row["reservation_id"] else ()
    props: tuple[str, ...] = ()
    if row["owner_type"] == "property_manager":
        props = tuple((row["decision"] or {}).get("property_ids", []))
    return Audience(
        admin=True,
        vendor_ids=vendor_ids,
        reservation_ids=rsv,
        property_ids=props,
        worker_ids=(row["worker_id"],) if vendor_ids and row["worker_id"] else (),
    )


def publish(services: Any, row: Row, what: str) -> None:
    at = services.now()
    aud = audience_for(row)
    summary = f"{row['title']} ({row['status']})"
    if row["type"] == "decision":
        if row["owner_type"] == "guest":
            services.bus.publish(
                "consent.created" if what == "created" else "status.updated",
                row["id"],
                summary,
                at,
                aud,
            )
        elif row["owner_type"] == "property_manager":
            services.bus.publish(
                "consent.created" if what == "created" else "issue.updated",
                row["id"],
                summary,
                at,
                aud,
            )
        services.bus.publish(
            "decision.requested"
            if what == "created"
            else "decision.made"
            if row["status"] == "decided"
            else "ticket.updated",
            row["id"],
            summary,
            at,
            Audience(),
        )
        return
    if row["owner_type"] == "vendor":
        kind = {"created": "ticket.offered", "cancelled": "ticket.cancelled"}.get(
            what, "ticket.updated"
        )
        if row["status"] == "offered" and what != "created":
            kind = "ticket.offered"
        services.bus.publish(kind, row["id"], summary, at, aud)
        if kind == "ticket.updated":
            return  # The vendor event already includes the admin audience.
    services.bus.publish("ticket.updated", row["id"], summary, at, Audience())


async def add_update(
    tx: Tx, ticket_id: int, *, by: str, kind: str, body: dict[str, Any], at: datetime
) -> Row:
    return await tx.insert(
        ticket_updates, {"ticket_id": ticket_id, "at": at, "by": by, "kind": kind, "body": body}
    )


async def transition(
    tx: Tx, services: Any, ticket: Row, status: str, *, by: str, **fields: Any
) -> Row:
    if status not in ALLOWED.get(ticket["status"], set()) and status != ticket["status"]:
        raise TicketError("bad_transition", f"Ticket is {ticket['status']}, cannot become {status}")
    row = await tx.set(tickets, ticket["id"], status=status, updated_at=services.now(), **fields)
    assert row is not None
    if status == "blocked":
        from app.ontology import ground as ontology_ground

        await ontology_ground.run_cascades(
            tx,
            services,
            from_key=f"ticket_status:{status}",
            unit_id=row["unit_id"],
            reservation_id=row["reservation_id"],
            case_id=row["case_id"],
            fault_id=row["fault_id"],
        )
    tx.after_commit(lambda: publish(services, row, status))
    return row


async def notify_sessions(
    tx: Tx, services: Any, ticket: Row, what: str, *, by: str, extra: dict[str, Any] | None = None
) -> int:
    """Emit one ``ticket_update`` event that wakes every case and fault linked to the ticket."""
    rows = await links(tx, ticket["id"])
    case_ids = sorted(
        {r["subject_id"] for r in rows if r["subject_type"] == "case"}
        | set(ticket["case_ids"] or [])
        | ({ticket["case_id"]} if ticket["case_id"] else set())
    )
    fault_ids = sorted(
        {r["subject_id"] for r in rows if r["subject_type"] == "fault"}
        | ({ticket["fault_id"]} if ticket["fault_id"] else set())
    )
    need_ids = sorted({r["subject_id"] for r in rows if r["subject_type"] == "need"})
    if need_ids:
        from app.db.models import needs

        for n in await tx.all(tx.select(needs, needs.c.id.in_(need_ids))):
            if n["case_id"] not in case_ids:
                case_ids.append(n["case_id"])
    now = services.now()
    ev = internal(
        "ticket_update",
        now,
        {
            "ticket_id": ticket["id"],
            "what": what,
            "status": ticket["status"],
            "by": by,
            "case_ids": case_ids,
            "fault_ids": fault_ids,
            **(extra or {}),
        },
        f"Ticket {ticket['id']} ({ticket['title']}): {what} by {by}",
        dedupe=f"ticket:{ticket['id']}:{what}:{now.isoformat()}:{by}",
    )
    await enqueue(tx, services, ev)
    if what == "accepted" and case_ids and (extra or {}).get("vendor_id"):
        tx.after_commit(
            lambda: services.bus.publish(
                "ticket.vendor_accepted",
                ticket["id"],
                "Vendor accepted work",
                now,
                Audience(admin=False),
                case_ids=case_ids,
            )
        )
    plan_settings = (ticket["brief"] or {}).get("planning") or {}
    if (
        ticket["unit_id"]
        and isinstance(plan_settings, dict)
        and plan_settings.get("repair_before_departure_clean")
        and what in ("quote_approved", "quote_declined")
    ):
        from app.planning.service import request_replan

        quote_update_id = (ticket["brief"]["quote"] or {}).get("update_id")
        await request_replan(
            tx,
            services,
            [ticket["unit_id"]],
            what,
            key=f"{what}:{ticket['id']}:{quote_update_id}",
        )
    return len(case_ids) + len(fault_ids)


async def open_tickets_for(
    tx: Tx, *, case_id: int | None = None, fault_id: int | None = None
) -> list[Row]:
    where = [tickets.c.status.in_(OPEN_TICKET_STATUSES)]
    ids: set[int] = set()
    if case_id:
        link_rows = await tx.all(
            tx.select(
                ticket_links,
                ticket_links.c.subject_type == "case",
                ticket_links.c.subject_id == case_id,
            )
        )
        ids |= {r["ticket_id"] for r in link_rows}
        where.append(
            sa.or_(
                tickets.c.case_id == case_id,
                tickets.c.id.in_(ids or {0}),
                tickets.c.case_ids.any(case_id),
            )
        )
    if fault_id:
        where.append(tickets.c.fault_id == fault_id)
    return await tx.all(tx.select(tickets, *where).order_by(tickets.c.id))
