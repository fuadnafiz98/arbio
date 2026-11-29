"""Facts with their sources and one status each (plan section 12).

A fact is (subject, attribute). Each source that states it is a ``fact_sources`` row.
Sources that are only claims (a guest, a web result, a job status) never confirm a
fact; authoritative sources confirm it when they agree and make it ``conflicting``
when they do not.
"""

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import sqlalchemy as sa

from app.db.models import fact_sources, facts, reservations, units
from app.db.session import Row, Tx

# Facts that only a guest who paid the extra may hear (extra -> attributes).
PAID_ACCESS: dict[str, tuple[str, ...]] = {"garage": ("garage_entry", "garage_remote_location")}
# Names of a booked extra that pays for each access.
PAID_EXTRA_NAMES: dict[str, str] = {"garage": r"garage|parking|stellplatz"}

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


def paid_extras(rsv: Row | Mapping[str, Any] | None) -> set[str]:
    """The PAID_ACCESS keys this stay paid for: a matching extra on a paid booking."""
    if rsv is None or rsv.get("payment_state") != "paid":
        return set()
    extras = ((rsv.get("raw") or {}).get("pricing") or {}).get("extras") or []
    names = [str(e.get("name") or "") for e in extras if isinstance(e, dict)]
    return {
        key
        for key, pattern in PAID_EXTRA_NAMES.items()
        if any(re.search(pattern, n, re.IGNORECASE) for n in names)
    }


def scope_chain(unit: Row | Mapping[str, Any] | None) -> list[str]:
    """Unit, building, property and city ids of a flat, most specific first."""
    if not unit:
        return []
    keys = ("resource_id", "building_id", "property_id", "city_id")
    return [unit[k] for k in keys if unit.get(k)]


@dataclass
class AgentView:
    """Facts as the agent may read them, and what was hidden from it."""

    facts: list[dict[str, Any]] = field(default_factory=list)
    # Raw values of facts held back until an extra is paid; they must not be said.
    withheld: list[str] = field(default_factory=list)
    # fact id -> {predicate, why} for facts whose predicate is disputed.
    disputed: dict[int, dict[str, Any]] = field(default_factory=dict)
    # Evidence source_ref of a disputed predicate -> {predicate, why}.
    evidence: dict[str, dict[str, Any]] = field(default_factory=dict)

    def knowledge(self, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Knowledge items with disputed sources tagged and withheld lines removed."""
        out = []
        for item in items:
            item = dict(item)
            if item.get("source_ref") in self.evidence:
                item["disputed"] = self.evidence[item["source_ref"]]
            if self.withheld and item.get("text"):
                lines = [
                    line
                    for line in str(item["text"]).split("\n")
                    if not any(w.lower() in line.lower() for w in self.withheld)
                ]
                item["text"] = "\n".join(lines).strip()
                if not item["text"]:
                    continue
            out.append(item)
        return out


async def agent_view(
    tx: Tx,
    rows: Iterable[Mapping[str, Any]],
    scope_ids: list[str] | set[str],
    *,
    paid: set[str] | None = None,
) -> AgentView:
    """Hide what the agent must not treat as settled or may not share yet.

    A fact under a disputed ontology predicate reads ``conflicting`` with no value. A
    paid-access fact (PAID_ACCESS) reads ``withheld`` with no value unless the stay
    paid for it; its raw values come back in ``withheld``. Credentials are untouched.
    """
    from app.ontology.ground import disputed_fact_attrs

    disputed = await disputed_fact_attrs(tx, scope_ids)
    locked = {a for key, attrs in PAID_ACCESS.items() if key not in (paid or set()) for a in attrs}
    view = AgentView()
    for pred in disputed.values():
        why = (pred.get("resolver_spec") or {}).get("conflict_summary") or "sources disagree"
        info = {"predicate": pred["slug"], "why": why}
        for ev in pred.get("evidence") or []:
            if isinstance(ev, dict) and ev.get("source_ref"):
                view.evidence[ev["source_ref"]] = info
    for row in rows:
        f = dict(row)
        attr = f.get("attribute")
        if not f.get("is_credential") and attr in disputed:
            pred = disputed[attr]
            why = (pred.get("resolver_spec") or {}).get("conflict_summary") or "sources disagree"
            f.update(status="conflicting", value=None)
            f["disputed"] = {"predicate": pred["slug"], "why": why}
            if f.get("id") is not None:
                view.disputed[int(f["id"])] = f["disputed"]
            _hide_source_values(f)
        elif not f.get("is_credential") and attr in locked:
            values = [f.get("value")] + [s.get("value") for s in f.get("sources") or []]
            view.withheld += [str(v) for v in values if v and str(v) not in view.withheld]
            f.update(status="withheld", value=None)
            _hide_source_values(f)
        view.facts.append(f)
    return view


def _hide_source_values(f: dict[str, Any]) -> None:
    if f.get("sources"):
        f["sources"] = [{**s, "value": None} for s in f["sources"]]


async def view_for_stay(
    tx: Tx, *, unit_id: str | None, reservation_id: str | None
) -> tuple[AgentView, list[str]]:
    """The agent view of a stay's facts (flat layers and booking) and the flat's scope chain."""
    unit = await tx.get(units, unit_id) if unit_id else None
    scope = scope_chain(unit) or ([unit_id] if unit_id else [])
    rsv = await tx.get(reservations, reservation_id) if reservation_id else None
    subjects = scope + ([reservation_id] if reservation_id else [])
    view = await agent_view(tx, await facts_for(tx, subjects), scope, paid=paid_extras(rsv))
    return view, scope
