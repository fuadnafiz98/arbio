"""When a ticket's proof is satisfied (plan section 5).

A ticket its owner marks done is ``done_claimed``. It becomes ``proven`` only on its
proof type: a device reading, a photo, a staff note or the guest's confirmation.
"""

from typing import Any

from app.db.models import ticket_links, ticket_updates, tickets
from app.db.session import Row, Tx

PROOF_KINDS = {"photo", "staff_note", "reading", "device_reading", "guest_confirms", "decided"}


def satisfies(proof_type: str | None, item: dict[str, Any]) -> bool:
    kind = item.get("kind")
    if proof_type in (None, "", "none"):
        return True
    if proof_type == "photo":
        return kind == "photo" and bool(item.get("url") or item.get("urls"))
    if proof_type == "staff_note":
        return (
            kind == "staff_note"
            and bool(item.get("note"))
            and item.get("by_role") in ("admin", "vendor")
        )
    if proof_type == "reading":
        return kind == "reading" and item.get("match") is True
    if proof_type == "device_reading":
        return kind == "device_reading" and bool(item.get("ok"))
    if proof_type == "guest_confirms":
        return kind == "guest_confirms"
    return False


def any_satisfies(proof_type: str | None, items: list[dict[str, Any]]) -> bool:
    return any(satisfies(proof_type, i) for i in items)


async def jobs_for_need(tx: Tx, need: Row) -> list[Row]:
    links = tx.select_cols(ticket_links, ticket_links.c.ticket_id).where(
        ticket_links.c.subject_type == "need", ticket_links.c.subject_id == need["id"]
    )
    query = tx.select(tickets, tickets.c.type == "job", tickets.c.id.in_(links))
    if need["reopened"] and need["situation_type"] == "something_broken":
        superseded = tx.select_cols(ticket_updates, ticket_updates.c.ticket_id).where(
            ticket_updates.c.kind == "repair_reopened",
            ticket_updates.c.body["need_id"].as_integer() == need["id"],
        )
        query = query.where(tickets.c.id.not_in(superseded))
    return await tx.all(query)


def repair_work_proven(jobs: list[Row]) -> bool:
    return (
        bool(jobs)
        and all(job["status"] == "proven" for job in jobs)
        and any(
            job["owner_type"] == "vendor" and any_satisfies(job["proof_type"], job["proof"] or [])
            for job in jobs
        )
    )
