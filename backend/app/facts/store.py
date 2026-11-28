"""Facts with their sources and one status each (plan section 12).

A fact is (subject, attribute). Each source that states it is a ``fact_sources`` row.
Sources that are only claims (a guest, a web result, a job status) never confirm a
fact; authoritative sources confirm it when they agree and make it ``conflicting``
when they do not.
"""

from datetime import datetime
from typing import Any

import sqlalchemy as sa

from app.db.models import fact_sources, facts
from app.db.session import Row, Tx

CLAIM_SOURCES = {"guest", "web", "job_status", "vendor_claim", "staff_claim", "dispute"}
STATUSES = ("confirmed", "conflicting", "claimed", "unknown")


async def get_fact(tx: Tx, subject: str, attribute: str) -> Row | None:
    return await tx.first(
        tx.select(facts, facts.c.subject == subject, facts.c.attribute == attribute)
    )


async def ensure_fact(
    tx: Tx,
    subject: str,
    attribute: str,
    *,
    visibility: str = "guest",
    is_credential: bool = False,
) -> Row:
    existing = await get_fact(tx, subject, attribute)
    if existing:
        return existing
    stmt = (
        sa.dialects.postgresql.insert(facts)
        .values(
            organisation_id=tx.org,
            subject=subject,
            attribute=attribute,
            visibility=visibility,
            is_credential=is_credential,
            status="unknown",
        )
        .on_conflict_do_nothing(constraint="uq_facts_subject_attr")
        .returning(facts)
    )
    row = await tx.first(stmt)
    return row or await get_fact(tx, subject, attribute)  # type: ignore[return-value]


async def add_source(
    tx: Tx,
    *,
    subject: str,
    attribute: str,
    value: str | None,
    source_type: str,
    source_ref: str,
    source_at: datetime | None = None,
    visibility: str = "guest",
    is_credential: bool = False,
    note: str | None = None,
    recompute: bool = True,
) -> Row:
    fact = await ensure_fact(
        tx, subject, attribute, visibility=visibility, is_credential=is_credential
    )
    stmt = (
        sa.dialects.postgresql.insert(fact_sources)
        .values(
            organisation_id=tx.org,
            fact_id=fact["id"],
            value=value,
            source_type=source_type,
            source_ref=source_ref,
            source_at=source_at,
            note=note,
        )
        .on_conflict_do_update(
            constraint="uq_fact_sources_fact_ref",
            set_={"value": value, "source_at": source_at, "note": note},
        )
    )
    await tx.execute(stmt)
    if recompute and not is_credential:
        return await recompute_status(tx, fact["id"])
    return fact


async def sources_of(tx: Tx, fact_id: int) -> list[Row]:
    return await tx.all(
        tx.select(fact_sources, fact_sources.c.fact_id == fact_id).order_by(
            fact_sources.c.source_at.nulls_first(), fact_sources.c.id
        )
    )


async def recompute_status(tx: Tx, fact_id: int, *, at: datetime | None = None) -> Row:
    fact = await tx.get(facts, fact_id)
    assert fact is not None
    srcs = await sources_of(tx, fact_id)
    authoritative = [s for s in srcs if s["source_type"] not in CLAIM_SOURCES]
    claims = [s for s in srcs if s["source_type"] in CLAIM_SOURCES]
    values = {_norm(s["value"]) for s in authoritative}
    if fact["confirmed_how"] in ("resolved", "reading", "authoritative") and fact["value"]:
        # A person or a reading settled it. Only a newer authoritative source reopens it.
        settled_at = fact["updated_at"]
        newer = [
            s
            for s in authoritative
            if s["source_at"]
            and settled_at
            and s["source_at"] > settled_at
            and _norm(s["value"]) != _norm(fact["value"])
        ]
        status, value = ("conflicting", None) if newer else ("confirmed", fact["value"])
    elif not authoritative:
        status = "claimed" if claims else "unknown"
        value = claims[-1]["value"] if claims else None
    elif len(values) == 1:
        status, value = "confirmed", authoritative[-1]["value"]
    else:
        status, value = "conflicting", None
    row = await tx.set(
        facts,
        fact_id,
        status=status,
        value=value,
        updated_at=at if at is not None else sa.func.now(),
    )
    assert row is not None
    return row


async def resolve(
    tx: Tx,
    fact_id: int,
    value: str,
    *,
    by: str,
    how: str = "resolved",
    at: datetime | None = None,
) -> Row:
    """Confirm a value chosen by a person or read on site."""
    row = await tx.set(
        facts,
        fact_id,
        status="confirmed",
        value=value,
        confirmed_by=by,
        confirmed_how=how,
        updated_at=at if at is not None else sa.func.now(),
    )
    assert row is not None
    return row


async def facts_for(tx: Tx, subjects: list[str]) -> list[dict[str, Any]]:
    """Facts about these subjects, each with its number of sources. Never a credential value."""
    if not subjects:
        return []
    rows = await tx.all(tx.select(facts, facts.c.subject.in_(subjects)).order_by(facts.c.id))
    out = []
    for f in rows:
        srcs = await sources_of(tx, f["id"])
        out.append(
            {
                "id": f["id"],
                "subject": f["subject"],
                "attribute": f["attribute"],
                "value": f["value"],
                "status": f["status"],
                "visibility": f["visibility"],
                "is_credential": f["is_credential"],
                "sources": [
                    {
                        "source_type": s["source_type"],
                        "source_ref": s["source_ref"],
                        "source_at": s["source_at"].isoformat() if s["source_at"] else None,
                        # Credential sources hold fingerprints; values never leave the vault.
                        "value": None if f["is_credential"] else s["value"],
                    }
                    for s in srcs
                ],
            }
        )
    return out


def _norm(value: str | None) -> str:
    return (value or "").strip().lower()
