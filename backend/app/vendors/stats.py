"""How past jobs went, per vendor (the ``vendor_stats`` view of plan section 5, in code).

Counted from ``tickets`` and ``ticket_updates``:

- ``jobs_done``: the vendor's tickets that are ``proven``;
- ``declined``: tickets with a ``ticket_updates`` row ``{"outcome": "declined",
  "vendor_id": id}`` or that list the vendor in ``excluded_vendor_ids`` (unless that
  was a missed answer);
- ``unanswered``: tickets with an update ``{"outcome": "unanswered", "vendor_id": id}``
  and the vendor's own tickets that ``expired``;
- ``reopened``: updates ``{"outcome": "reopened", "vendor_id": id}`` or a ``change``
  update with ``"reopened": true`` on one of the vendor's tickets;
- ``median_minutes_to_accept``: from the ticket's creation to ``accepted_at``;
- ``last_job_at``: when the last proven job finished.
"""

import statistics
from datetime import datetime
from typing import Any

import sqlalchemy as sa

from app.db.models import OPEN_TICKET_STATUSES, ticket_updates, tickets
from app.db.session import Tx


def _finished_at(row: Any) -> datetime | None:
    raw = (row["result"] or {}).get("finished_at") if isinstance(row["result"], dict) else None
    if raw:
        try:
            return datetime.fromisoformat(raw)
        except ValueError:
            pass
    return row["updated_at"]


async def stats(tx: Tx, vendor_id: int) -> dict[str, Any]:
    ref = str(vendor_id)
    owned = await tx.all(
        tx.select_cols(
            tickets,
            tickets.c.id,
            tickets.c.status,
            tickets.c.created_at,
            tickets.c.accepted_at,
            tickets.c.updated_at,
            tickets.c.result,
        ).where(tickets.c.owner_type == "vendor", tickets.c.owner_ref == ref)
    )
    owned_ids = {r["id"] for r in owned}
    done = [r for r in owned if r["status"] == "proven"]
    excluded = set(
        await tx.scalars(
            tx.select_cols(tickets, tickets.c.id).where(
                tickets.c.excluded_vendor_ids.any(vendor_id)
            )
        )
    )
    outcome = ticket_updates.c.body["outcome"].astext
    marked = await tx.all(
        tx.select_cols(ticket_updates, ticket_updates.c.ticket_id, outcome.label("outcome")).where(
            ticket_updates.c.body["vendor_id"].astext == ref,
            outcome.in_(("declined", "unanswered", "reopened")),
        )
    )
    reopen_changes = set()
    if owned_ids:
        reopen_changes = set(
            await tx.scalars(
                tx.select_cols(ticket_updates, ticket_updates.c.ticket_id).where(
                    ticket_updates.c.ticket_id.in_(owned_ids),
                    ticket_updates.c.body["reopened"].astext == "true",
                )
            )
        )
    unanswered = {m["ticket_id"] for m in marked if m["outcome"] == "unanswered"}
    unanswered |= {r["id"] for r in owned if r["status"] == "expired"}
    declined = {m["ticket_id"] for m in marked if m["outcome"] == "declined"}
    declined |= excluded - unanswered
    reopened = {m["ticket_id"] for m in marked if m["outcome"] == "reopened"} | reopen_changes
    minutes = [
        (r["accepted_at"] - r["created_at"]).total_seconds() / 60
        for r in owned
        if r["accepted_at"] and r["created_at"] and r["accepted_at"] >= r["created_at"]
    ]
    finished = [f for f in (_finished_at(r) for r in done) if f is not None]
    return {
        "jobs_done": len(done),
        "declined": len(declined),
        "unanswered": len(unanswered),
        "reopened": len(reopened),
        "median_minutes_to_accept": round(statistics.median(minutes), 1) if minutes else None,
        "last_job_at": max(finished) if finished else None,
        "open_jobs": sum(1 for r in owned if r["status"] in OPEN_TICKET_STATUSES),
    }


async def offers_total(tx: Tx, vendor_id: int) -> int:
    """Every ticket ever offered to the vendor: its own plus the ones it let go."""
    return await tx.count(
        tickets,
        sa.or_(
            sa.and_(tickets.c.owner_type == "vendor", tickets.c.owner_ref == str(vendor_id)),
            tickets.c.excluded_vendor_ids.any(vendor_id),
        ),
    )
