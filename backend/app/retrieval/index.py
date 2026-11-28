"""Chunk knowledge, notes, FAQs, job notes and emails into ``knowledge_chunks``.

Every chunk keeps its scope, so search can filter by scope before ranking (section 13).
Text is already scrubbed of credentials when it gets here.
"""

import re
from datetime import datetime

from app.db.models import knowledge_chunks
from app.db.session import Tx

MAX_CHARS = 600


def chunk(text: str) -> list[str]:
    parts = [p.strip() for p in re.split(r"\n\s*\n|\n(?=#)", text) if p.strip()]
    chunks: list[str] = []
    buf = ""
    for p in parts:
        if len(buf) + len(p) + 1 > MAX_CHARS and buf:
            chunks.append(buf)
            buf = p
        else:
            buf = f"{buf}\n{p}" if buf else p
    if buf:
        chunks.append(buf)
    return chunks


async def add(
    tx: Tx,
    *,
    source_type: str,
    source_ref: str,
    scope_type: str,
    scope_id: str | None,
    title: str | None,
    text: str,
    source_at: datetime | None,
) -> int:
    rows = [
        {
            "source_type": source_type,
            "source_ref": source_ref,
            "scope_type": scope_type,
            "scope_id": scope_id,
            "title": title,
            "text": piece,
            "source_at": source_at,
        }
        for piece in chunk(text)
    ]
    return await tx.insert_many(knowledge_chunks, rows)
