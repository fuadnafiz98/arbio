"""Precedents: closed needs, what was done and how it ended (plan section 13)."""

from typing import Any

import sqlalchemy as sa

from app.db.models import precedents, tickets
from app.db.session import Tx


async def top(
    tx: Tx,
    situation_type: str | None,
    *,
    unit_id: str | None,
    family: str | None = None,
    limit: int = 3,
) -> list[dict[str, Any]]:
    stmt = tx.select(precedents)
    if situation_type:
        stmt = stmt.where(precedents.c.situation_type == situation_type)
    stmt = stmt.order_by(
        (precedents.c.unit_id == unit_id).desc().nulls_last(),
        (precedents.c.fault_family == family).desc().nulls_last(),
        precedents.c.id.desc(),
    ).limit(limit)
    out = [
        {
            "situation_type": r["situation_type"],
            "unit_id": r["unit_id"],
            "what_was_done": r["what_was_done"],
            "compensation": r["compensation"],
            "outcome": r["outcome"],
            "decided_by_team": r["decided_by_team"],
            "source_ref": r["source_ref"],
        }
        for r in await tx.all(stmt)
    ]
    if len(out) < limit and unit_id:
        # Past finished jobs on the same unit are precedents too.
        rows = await tx.all(
            tx.select(
                tickets,
                tickets.c.unit_id == unit_id,
                tickets.c.status == "proven",
                tickets.c.type == "job",
            )
            .where(sa.not_(tickets.c.title.ilike("departure clean%")))
            .order_by(tickets.c.updated_at.desc())
            .limit(limit - len(out))
        )
        out += [
            {
                "situation_type": "job",
                "unit_id": unit_id,
                "what_was_done": r["title"],
                "compensation": None,
                "outcome": (r["result"] or {}).get("note"),
                "decided_by_team": None,
                "source_ref": f"job:{r['pack_job_id'] or r['id']}",
            }
            for r in rows
        ]
    return out
