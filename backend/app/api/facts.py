"""Facts, knowledge fixes, stay changes and payouts (plan sections 12 and 24.12). Role ``admin``.

Credential values never leave this module: facts and their sources carry handles and
fingerprint-free statuses only, and a new value sent to ``/facts/{id}/resolve`` goes
straight into the vault and is not echoed back.
"""

import re
from datetime import date
from typing import Annotated, Any, Literal

import sqlalchemy as sa
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field, model_validator

from app.api.deps import ApiError, get_services, jsonable, page, require_permission
from app.db.models import (
    cases,
    credentials,
    fact_sources,
    facts,
    knowledge,
    knowledge_chunks,
    knowledge_fixes,
    needs,
    payouts,
    properties,
    reservation_changes,
    reservations,
    tickets,
    units,
)
from app.db.session import Row, Tx
from app.events.envelope import internal
from app.events.queue import enqueue
from app.facts import store as fact_store
from app.identity.claims import ADMIN, Claims
from app.identity.scope import not_found
from app.ingest import credentials as vault_store
from app.ingest.redact import ATTRIBUTES, Scope, make_handle, parse_handle
from app.retrieval import index as chunk_index
from app.services import Services
from app.stays.availability import LIVE
from app.timeutil import DEFAULT_ZONE as BERLIN

router = APIRouter(tags=["facts"])

AdminClaims = Annotated[Claims, Depends(ADMIN)]
Svc = Annotated[Services, Depends(get_services)]
Limit = Annotated[int, Query(ge=1, le=500)]
KIND_OF_ATTRIBUTE = {attr: kind for kind, attr in ATTRIBUTES.items()}


# --------------------------------------------------------------------------- shared lookups


async def units_for_subject(tx: Tx, subject: str) -> list[str]:
    if subject.startswith("unt-"):
        return [subject]
    if subject.startswith(("bld-", "prp-", "cty-")):
        col = {"bld-": units.c.building_id, "prp-": units.c.property_id, "cty-": units.c.city_id}[
            subject[:4]
        ]
        return list(
            await tx.scalars(tx.select_cols(units, units.c.resource_id).where(col == subject))
        )
    return []


async def dependent_stays(tx: Tx, subject: str, today: date) -> list[dict[str, Any]]:
    where: list[Any] = [
        reservations.c.lifecycle_state.in_(LIVE),
        reservations.c.departure_date >= today,
    ]
    if subject.startswith("rsv-"):
        where.append(reservations.c.resource_id == subject)
    else:
        unit_ids = await units_for_subject(tx, subject)
        if not unit_ids:
            return []
        where.append(reservations.c.unit_id.in_(unit_ids))
    rows = await tx.all(tx.select(reservations, *where).order_by(reservations.c.arrival_date))
    return [
        {
            "reservation_id": r["resource_id"],
            "unit_id": r["unit_id"],
            "arrival": r["arrival_date"].isoformat(),
            "departure": r["departure_date"].isoformat(),
        }
        for r in rows
    ]


def handle_of(fact: Row) -> str | None:
    if not fact["is_credential"]:
        return None
    if fact["value"] and parse_handle(fact["value"]):
        return fact["value"]
    kind = KIND_OF_ATTRIBUTE.get(fact["attribute"], fact["attribute"])
    return make_handle(fact["subject"], kind)


async def fact_view(tx: Tx, fact: Row, today: date) -> dict[str, Any]:
    srcs = await fact_store.sources_of(tx, fact["id"])
    handle = handle_of(fact)
    cred_rows: dict[str, Row] = {}
    if handle:
        for r in await tx.all(tx.select(credentials, credentials.c.handle == handle)):
            cred_rows[r["source_ref"]] = r
    sources = []
    for s in srcs:
        item = {
            "source_type": s["source_type"],
            "source_ref": s["source_ref"],
            "source_at": s["source_at"],
            "value": None if fact["is_credential"] else s["value"],
        }
        cred = cred_rows.get(s["source_ref"])
        if cred:
            item |= {
                "credential_status": cred["status"],
                "valid_from": cred["valid_from"],
                "valid_to": cred["valid_to"],
            }
        sources.append(item)
    return {
        "id": fact["id"],
        "subject": fact["subject"],
        "attribute": fact["attribute"],
        "value": handle if fact["is_credential"] else fact["value"],
        "status": fact["status"],
        "visibility": fact["visibility"],
        "is_credential": fact["is_credential"],
        "confirmed_by": fact["confirmed_by"],
        "confirmed_how": fact["confirmed_how"],
        "updated_at": fact["updated_at"],
        "sources": sources,
        "dependent_stays": await dependent_stays(tx, fact["subject"], today),
    }


# --------------------------------------------------------------------------- facts


@router.get("/facts")
async def list_facts(
    claims: AdminClaims,
    services: Svc,
    status: str | None = None,
    scope_id: str | None = None,
    attribute: str | None = None,
    limit: Limit = 50,
    cursor: str | None = None,
) -> dict:
    today = services.now().astimezone(BERLIN).date()
    async with services.db.tx() as tx:
        where = []
        if status:
            where.append(facts.c.status == status)
        if attribute:
            where.append(facts.c.attribute == attribute)
        if scope_id:
            where.append(facts.c.subject.in_([scope_id, *await units_for_subject(tx, scope_id)]))
        rows = await tx.all(tx.select(facts, *where).order_by(facts.c.id))
        chunk = page(rows, limit, cursor)
        items = [await fact_view(tx, f, today) for f in chunk["items"]]
    return jsonable({"items": items, "next_cursor": chunk["next_cursor"]})


@router.get("/facts/vocabulary")
async def facts_vocabulary(claims: AdminClaims, services: Svc) -> dict:
    """The core facts and certified ontology predicates a rule may use (plan section 24.10)."""
    from app.ontology import ground as ontology_ground
    from app.rules.vocabulary import vocabulary_list

    async with services.db.tx() as tx:
        certified = await ontology_ground.certified_predicates(tx)
    return jsonable({"items": vocabulary_list(certified)})


@router.get("/facts/{fact_id}")
async def get_fact(fact_id: int, claims: AdminClaims, services: Svc) -> dict:
    today = services.now().astimezone(BERLIN).date()
    async with services.db.tx() as tx:
        fact = await tx.get(facts, fact_id)
        if fact is None:
            raise not_found("fact")
        return jsonable(await fact_view(tx, fact, today))


class ResolveIn(BaseModel):
    confirmed_source_ref: str | None = None
    new_value: str | None = Field(default=None, min_length=1, max_length=500, repr=False)
    note: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def one_of(self) -> "ResolveIn":
        if (self.confirmed_source_ref is None) == (self.new_value is None):
            raise ValueError("Give exactly one of confirmed_source_ref or new_value")
        return self


def _norm(value: str | None) -> str:
    return (value or "").strip().lower()


def _overlap(a: Row, b: Row) -> bool:
    """Two credential rows are valid at the same time (open ends are unbounded)."""
    a_from, a_to, b_from, b_to = a["valid_from"], a["valid_to"], b["valid_from"], b["valid_to"]
    return (a_from is None or b_to is None or a_from < b_to) and (
        b_from is None or a_to is None or b_from < a_to
    )


async def fix_target(tx: Tx, source_ref: str) -> dict[str, Any] | None:
    """The text a losing source lives in: a knowledge entry or a unit/property note."""
    if source_ref.startswith("kne-"):
        k = await tx.get(knowledge, source_ref)
        if k:
            return {"kind": "knowledge", "text": k["body"], "owner": k["created_by"]}
        return None
    if source_ref.endswith(":notes"):
        rid = source_ref.removesuffix(":notes")
        table = units if rid.startswith("unt-") else properties
        row = await tx.get(table, rid)
        if row is None:
            return None
        text = ((row["raw"] or {}).get("operationalInfo") or {}).get("notes")
        if text:
            return {
                "kind": "unit_note" if table is units else "property_note",
                "text": text,
                "owner": None,
            }
    return None


def proposed_text(
    current: str, *, old: str | None, new: str, is_credential: bool, attribute: str, on: date
) -> str:
    """The corrected text. For a credential the handle stays; the value never enters text."""
    stamp = on.isoformat()
    if is_credential:
        if new in current:
            return current.replace(new, f"{new} (confirmed {stamp})", 1)
        return (
            current.rstrip()
            + f"\n{attribute.replace('_', ' ').capitalize()}: {new} (confirmed {stamp})."
        )
    if old and old.strip() and re.search(re.escape(old.strip()), current, re.IGNORECASE):
        return re.sub(re.escape(old.strip()), new, current, flags=re.IGNORECASE)
    return (
        current.rstrip() + f"\n{attribute.replace('_', ' ').capitalize()}: {new} (checked {stamp})."
    )


async def wake_cases(tx: Tx, services: Any, subject: str, fact_id: int) -> list[int]:
    """Every open case with an open need on the fact's flat, building or property."""
    unit_ids = await units_for_subject(tx, subject)
    conds = []
    if unit_ids:
        conds.append(cases.c.unit_id.in_(unit_ids))
    if subject.startswith("rsv-"):
        conds.append(cases.c.reservation_id == subject)
    if not conds:
        return []
    stmt = (
        tx.select_cols(cases, sa.distinct(cases.c.id))
        .join(needs, needs.c.case_id == cases.c.id)
        .where(cases.c.status == "open", needs.c.status == "open", sa.or_(*conds))
    )
    now = services.now()
    woken = sorted(await tx.scalars(stmt))
    for cid in woken:
        await enqueue(
            tx,
            services,
            internal(
                "timer",
                now,
                {"case_id": cid, "note": "fact resolved", "fact_id": fact_id},
                f"A fact this case depends on was confirmed (fact {fact_id})",
                dedupe=f"fact_resolved:{fact_id}:{cid}:{now.isoformat()}",
            ),
        )
    return woken


@router.post("/facts/{fact_id}/resolve")
async def resolve_fact(fact_id: int, body: ResolveIn, claims: AdminClaims, services: Svc) -> dict:
    await require_permission(services, claims, "fact:resolve", {"fact_id": fact_id}, {})
    now = services.now()
    today = now.astimezone(BERLIN).date()
    async with services.db.tx() as tx:
        fact = await tx.first(tx.select(facts, facts.c.id == fact_id).with_for_update())
        if fact is None:
            raise not_found("fact")
        srcs = await fact_store.sources_of(tx, fact_id)
        by = claims.sub
        if fact["is_credential"]:
            handle = handle_of(fact)
            assert handle is not None
            rows = await tx.all(tx.select(credentials, credentials.c.handle == handle))
            if body.confirmed_source_ref:
                winners = [r for r in rows if r["source_ref"] == body.confirmed_source_ref]
                if not winners:
                    raise ApiError(422, "unknown_source", "That source does not state this code")
                fps = {r["fingerprint"] for r in winners}
                for r in rows:
                    win = r["fingerprint"] in fps
                    overlaps = any(_overlap(r, w) for w in winners)
                    if win and r["status"] != "confirmed":
                        await tx.set(credentials, r["id"], status="confirmed")
                    elif not win and overlaps and r["status"] != "superseded":
                        await tx.set(credentials, r["id"], status="superseded")
                await vault_store.recompute_handle(tx, handle)
                await fact_store.resolve(tx, fact_id, handle, by=by, how="resolved")
                losing = [s for s in srcs if s["value"] not in fps]
            else:
                assert body.new_value is not None
                source_ref = f"admin:{by}:{now.isoformat()}"
                await vault_store.set_new_value(
                    tx, services.vault, handle, body.new_value, by=by, source_ref=source_ref, at=now
                )
                services.redactor.remember(body.new_value, handle)
                fp = services.vault.fingerprint(body.new_value)
                losing = [s for s in srcs if s["value"] != fp]
            confirmed_text = handle
        else:
            if body.confirmed_source_ref:
                chosen = next(
                    (s for s in srcs if s["source_ref"] == body.confirmed_source_ref), None
                )
                if chosen is None or chosen["value"] is None:
                    raise ApiError(422, "unknown_source", "That source does not state this fact")
                value = chosen["value"]
            else:
                value = (body.new_value or "").strip()
                await fact_store.add_source(
                    tx,
                    subject=fact["subject"],
                    attribute=fact["attribute"],
                    value=value,
                    source_type="admin",
                    source_ref=f"admin:{by}:{now.isoformat()}",
                    source_at=now,
                    note=body.note,
                    recompute=False,
                )
            await fact_store.resolve(tx, fact_id, value, by=by, how="resolved")
            losing = [
                s for s in srcs if s["value"] is not None and _norm(s["value"]) != _norm(value)
            ]
            confirmed_text = value
        stays = await dependent_stays(tx, fact["subject"], today)
        fix_ids = []
        for s in losing:
            target = await fix_target(tx, s["source_ref"])
            if target is None:
                continue
            text = proposed_text(
                target["text"],
                old=None if fact["is_credential"] else s["value"],
                new=confirmed_text,
                is_credential=fact["is_credential"],
                attribute=fact["attribute"],
                on=today,
            )
            evidence = [
                {
                    "fact_id": fact_id,
                    "subject": fact["subject"],
                    "attribute": fact["attribute"],
                    "losing_source_ref": s["source_ref"],
                    "losing_source_at": s["source_at"].isoformat() if s["source_at"] else None,
                    "confirmed_source_ref": body.confirmed_source_ref,
                    "new_value_given": body.new_value is not None,
                    "resolved_by": by,
                    "at": now.isoformat(),
                    "note": body.note,
                }
            ]
            existing = await tx.first(
                tx.select(
                    knowledge_fixes,
                    knowledge_fixes.c.source_ref == s["source_ref"],
                    knowledge_fixes.c.fact_id == fact_id,
                    knowledge_fixes.c.status == "pending",
                )
            )
            values = {
                "current_text": target["text"],
                "proposed_text": text,
                "evidence": evidence,
                "affected_stays": stays,
            }
            if existing:
                await tx.set(knowledge_fixes, existing["id"], **values)
                fix_ids.append(existing["id"])
            else:
                row = await tx.insert(
                    knowledge_fixes,
                    {
                        "source_ref": s["source_ref"],
                        "fact_id": fact_id,
                        "owner_person": target["owner"],
                        "status": "pending",
                        "created_at": now,
                        **values,
                    },
                )
                fix_ids.append(row["id"])
        woken = await wake_cases(tx, services, fact["subject"], fact_id)
        fact = await tx.get(facts, fact_id)
        assert fact is not None
        view = await fact_view(tx, fact, today)
    services.bus.publish("fact.resolved", fact_id, f"{fact['attribute']} confirmed", now)
    return jsonable({"fact": view, "knowledge_fix_ids": fix_ids, "woken_case_ids": woken})


# --------------------------------------------------------------------------- knowledge fixes


@router.get("/knowledge-fixes")
async def list_knowledge_fixes(
    claims: AdminClaims,
    services: Svc,
    status: str | None = None,
    mine: bool = False,
    limit: Limit = 50,
    cursor: str | None = None,
) -> dict:
    where = []
    if status:
        where.append(knowledge_fixes.c.status == status)
    if mine:
        where.append(knowledge_fixes.c.owner_person == claims.sub)
    async with services.db.tx() as tx:
        rows = await tx.all(tx.select(knowledge_fixes, *where).order_by(knowledge_fixes.c.id))
    return jsonable(page([dict(r) for r in rows], limit, cursor))


class FixDecision(BaseModel):
    decision: Literal["accept", "edit", "reject"]
    text: str | None = Field(default=None, max_length=20000)
    reason: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def text_for_edit(self) -> "FixDecision":
        if self.decision == "edit" and not (self.text or "").strip():
            raise ValueError("An edit needs text")
        return self


async def apply_text(tx: Tx, services: Any, source_ref: str, text: str) -> int:
    """Write the corrected text to its source and rebuild that source's search chunks."""
    await tx.execute(tx.delete(knowledge_chunks, knowledge_chunks.c.source_ref == source_ref))
    if source_ref.startswith("kne-"):
        k = await tx.get(knowledge, source_ref)
        if k is None:
            raise not_found("knowledge entry")
        raw = dict(k["raw"] or {})
        rev = dict(raw.get("latestRevision") or {})
        rev["bodyMarkdown"] = text
        raw["latestRevision"] = rev
        await tx.execute(
            tx.update(knowledge, knowledge.c.resource_id == source_ref).values(body=text, raw=raw)
        )
        n = 0
        for li in k["links"] or [{"resourceType": "org", "resourceId": None}]:
            n += await chunk_index.add(
                tx,
                source_type="knowledge",
                source_ref=source_ref,
                scope_type=li["resourceType"],
                scope_id=li["resourceId"],
                title=k["title"],
                text=text,
                source_at=services.now(),
            )
        return n
    rid = source_ref.removesuffix(":notes")
    table = units if rid.startswith("unt-") else properties
    row = await tx.get(table, rid)
    if row is None:
        raise not_found("note")
    raw = dict(row["raw"] or {})
    info = dict(raw.get("operationalInfo") or {})
    info["notes"] = text
    raw["operationalInfo"] = info
    await tx.execute(tx.update(table, table.c.resource_id == rid).values(raw=raw))
    scope_type = "unit" if table is units else row["layer"]
    return await chunk_index.add(
        tx,
        source_type="unit_note",
        source_ref=source_ref,
        scope_type=scope_type,
        scope_id=rid,
        title=f"{row['name']}: notes",
        text=text,
        source_at=services.now(),
    )


@router.post("/knowledge-fixes/{fix_id}/decide")
async def decide_knowledge_fix(
    fix_id: int, body: FixDecision, claims: AdminClaims, services: Svc
) -> dict:
    await require_permission(services, claims, "knowledge_fix:decide", {"fix_id": fix_id}, {})
    async with services.db.tx() as tx:
        fix = await tx.first(
            tx.select(knowledge_fixes, knowledge_fixes.c.id == fix_id).with_for_update()
        )
        if fix is None:
            raise not_found("knowledge fix")
        if fix["status"] != "pending":
            raise ApiError(409, "already_decided", f"The fix is {fix['status']}")
        if body.decision == "reject":
            row = await tx.set(
                knowledge_fixes, fix_id, status="rejected", decided_by=claims.sub, note=body.reason
            )
            return jsonable(dict(row or {}))
        text = fix["proposed_text"] if body.decision == "accept" else (body.text or "")
        # A code typed into an edit is taken out before it is stored (section 5).
        fact = await tx.get(facts, fix["fact_id"]) if fix["fact_id"] else None
        scope = Scope(
            None, fact["subject"] if fact and fact["subject"].startswith("unt-") else None
        )
        text, found = services.redactor.scrub(text, scope)
        for f in found:
            if f.scope_type:
                await vault_store.register(
                    tx, services.vault, f, source_ref=fix["source_ref"], source_at=services.now()
                )
            services.redactor.remember(f.value, f.handle)
        chunks = await apply_text(tx, services, fix["source_ref"], text or "")
        if fact and not fact["is_credential"] and fact["value"] is not None:
            # The source now states the confirmed value.
            await tx.execute(
                tx.update(
                    fact_sources,
                    fact_sources.c.fact_id == fact["id"],
                    fact_sources.c.source_ref == fix["source_ref"],
                ).values(value=fact["value"])
            )
            if fact["confirmed_how"] not in ("resolved", "reading", "authoritative"):
                await fact_store.recompute_status(tx, fact["id"])
        row = await tx.set(
            knowledge_fixes,
            fix_id,
            status="accepted" if body.decision == "accept" else "edited",
            proposed_text=text,
            decided_by=claims.sub,
            note=body.reason,
        )
    return jsonable({**dict(row or {}), "chunks": chunks})


# --------------------------------------------------------------------------- stay changes, payouts


async def _ticket_summary(tx: Tx, ticket_id: int | None) -> dict[str, Any] | None:
    if not ticket_id:
        return None
    t = await tx.get(tickets, ticket_id)
    if t is None:
        return None
    return {
        "id": t["id"],
        "title": t["title"],
        "kind": t["kind"],
        "status": t["status"],
        "owner_type": t["owner_type"],
        "owner_ref": t["owner_ref"],
        "decided_by": t["decided_by"],
        "decided_at": t["decided_at"],
        "result": t["result"],
    }


@router.get("/stay-changes")
async def list_stay_changes(
    claims: AdminClaims,
    services: Svc,
    reservation_id: str | None = None,
    case_id: int | None = None,
    limit: Limit = 50,
    cursor: str | None = None,
) -> dict:
    where = []
    if reservation_id:
        where.append(reservation_changes.c.reservation_id == reservation_id)
    if case_id is not None:
        where.append(reservation_changes.c.case_id == case_id)
    async with services.db.tx() as tx:
        rows = await tx.all(
            tx.select(reservation_changes, *where).order_by(reservation_changes.c.at.desc())
        )
        items = [
            {
                **dict(r),
                "decision_ticket": await _ticket_summary(tx, r["decision_ticket_id"]),
                "consent_ticket": await _ticket_summary(tx, r["consent_ticket_id"]),
            }
            for r in rows
        ]
    return jsonable(page(items, limit, cursor))


@router.get("/payouts")
async def list_payouts(
    claims: AdminClaims,
    services: Svc,
    reservation_id: str | None = None,
    case_id: int | None = None,
    limit: Limit = 50,
    cursor: str | None = None,
) -> dict:
    where = []
    if reservation_id:
        where.append(payouts.c.reservation_id == reservation_id)
    if case_id is not None:
        where.append(payouts.c.case_id == case_id)
    async with services.db.tx() as tx:
        rows = await tx.all(tx.select(payouts, *where).order_by(payouts.c.at.desc(), payouts.c.id))
        items = [
            {**dict(r), "decision_ticket": await _ticket_summary(tx, r["decision_ticket_id"])}
            for r in rows
        ]
    return jsonable(page(items, limit, cursor))
