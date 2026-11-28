"""Scoped full-text search over ``knowledge_chunks`` (plan section 13).

Scope before relevance: a chunk linked to another unit, building or property is never
returned, however similar. Every item carries its source, date and staleness.
"""

import re
from typing import Any

import sqlalchemy as sa

from app.db.models import knowledge_chunks, units
from app.db.session import Tx


async def scope_ids(tx: Tx, unit_id: str | None) -> list[tuple[str, str | None]]:
    scopes: list[tuple[str, str | None]] = [("org", None)]
    if not unit_id:
        return scopes
    unit = await tx.get(units, unit_id)
    if not unit:
        return scopes
    scopes += [
        ("unit", unit_id),
        ("building", unit["building_id"]),
        ("property", unit["property_id"]),
        ("city", unit["city_id"]),
    ]
    return scopes


def _query(text: str) -> str:
    words = [w for w in re.findall(r"[\wäöüß]{3,}", text.lower()) if w not in _STOP]
    return " | ".join(dict.fromkeys(words)) or "zzz"


_STOP = {
    "the",
    "and",
    "for",
    "you",
    "can",
    "with",
    "this",
    "that",
    "are",
    "our",
    "have",
    "not",
    "does",
    "der",
    "die",
    "das",
    "und",
    "ist",
    "wir",
    "ihr",
    "sie",
    "mit",
    "auf",
    "nicht",
    "eine",
    "what",
    "there",
    "where",
    "when",
    "please",
    "any",
    "would",
    "like",
    "will",
    "from",
    "but",
    "was",
}


async def search(
    tx: Tx, query: str, *, unit_id: str | None, limit: int = 5
) -> list[dict[str, Any]]:
    scopes = await scope_ids(tx, unit_id)
    scope_filter = sa.or_(
        *[
            sa.and_(knowledge_chunks.c.scope_type == st, knowledge_chunks.c.scope_id == sid)
            if sid
            else knowledge_chunks.c.scope_type == st
            for st, sid in scopes
        ]
    )
    tsq = sa.func.to_tsquery("simple", _query(query))
    rank = sa.func.ts_rank(knowledge_chunks.c.tsv, tsq)
    stmt = (
        sa.select(knowledge_chunks, rank.label("rank"))
        .where(
            knowledge_chunks.c.organisation_id == tx.org,
            scope_filter,
            knowledge_chunks.c.tsv.op("@@")(tsq),
        )
        .order_by(rank.desc(), knowledge_chunks.c.id)
        .limit(limit)
    )
    rows = await tx.all(stmt)
    return [
        {
            "source_type": r["source_type"],
            "source_ref": r["source_ref"],
            "scope": f"{r['scope_type']}:{r['scope_id']}",
            "title": r["title"],
            "text": r["text"],
            "source_at": r["source_at"].isoformat() if r["source_at"] else None,
            "stale": r["stale"],
            "rank": round(float(r["rank"]), 4),
        }
        for r in rows
    ]
