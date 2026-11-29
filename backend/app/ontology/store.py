"""CRUD, certification workflow, dispute resolution, paired-rule unblocking, and seeding."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import sqlalchemy as sa
from pydantic import ValidationError
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.db.models import (
    OPEN_TICKET_STATUSES,
    facts,
    knowledge_fixes,
    ontology_edges,
    ontology_predicates,
    ontology_systems,
    playbook_rules,
    vendors,
)
from app.db.session import Row, Tx
from app.events.stream import Audience
from app.ontology import ground
from app.ontology.schema import CertifyIn, EdgeIn, OntologyKind, PredicateIn, SystemIn
from app.settings import BACKEND_DIR
from app.timeutil import DEFAULT_ZONE as BERLIN

SEED_PATH = BACKEND_DIR / "config" / "ontology.seed.json"

TABLE_MAP = {
    "predicate": ontology_predicates,
    "system": ontology_systems,
    "edge": ontology_edges,
}

PATCHABLE_FIELDS: dict[str, set[str]] = {
    "predicate": {
        "value_type",
        "allowed_values",
        "resolver_kind",
        "resolver_spec",
        "scope_level",
        "visibility",
        "evidence",
    },
    "system": {
        "owner_party",
        "owner_ref",
        "hard_no_touch",
        "preferred_trade",
        "preferred_vendor_id",
        "attributes",
        "evidence",
    },
    "edge": {
        "relation",
        "to_type",
        "to_key",
        "scope_type",
        "scope_id",
        "conditions",
        "params",
        "evidence",
    },
}


class OntologyError(ValueError):
    def __init__(self, code: str, message: str, status: int = 422):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


def _now(services: Any) -> datetime:
    if services and hasattr(services, "now"):
        return services.now().astimezone(UTC)
    return datetime.now(UTC)


def _scrub_obj(services: Any, obj: Any) -> Any:
    redactor = getattr(services, "redactor", None) if services else None
    if redactor is None:
        return obj
    if isinstance(obj, str):
        cleaned, _ = redactor.scrub(obj)
        return cleaned
    if isinstance(obj, dict):
        return {k: _scrub_obj(services, v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_scrub_obj(services, v) for v in obj]
    return obj


def _invalidate(tx: Tx) -> None:
    ground.invalidate(tx.org)
    tx.after_commit(lambda org=tx.org: ground.invalidate(org))


def _protected_statuses(preserve_certified: bool) -> tuple[str, ...]:
    return ("retired", "certified") if preserve_certified else ("retired",)


async def summary(tx: Tx) -> dict[str, Any]:
    out: dict[str, dict[str, int]] = {}
    for kind, table in TABLE_MAP.items():
        rows = await tx.all(
            sa.select(table.c.status, sa.func.count().label("n"))
            .where(table.c.organisation_id == tx.org)
            .group_by(table.c.status)
        )
        counts = {"certified": 0, "draft": 0, "disputed": 0, "retired": 0}
        for r in rows:
            counts[r["status"]] = int(r["n"])
        counts["total"] = sum(counts.values())
        out[f"{kind}s"] = counts
    out["totals"] = {
        k: sum(out[g][k] for g in ("predicates", "systems", "edges"))
        for k in ("certified", "draft", "disputed", "retired", "total")
    }
    return out


async def list_predicates(tx: Tx, *, status: str | None = None) -> list[Row]:
    where = [ontology_predicates.c.status == status] if status else []
    return await tx.all(
        tx.select(ontology_predicates, *where).order_by(
            ontology_predicates.c.status, ontology_predicates.c.slug
        )
    )


async def list_systems(
    tx: Tx, *, scope_id: str | None = None, status: str | None = None
) -> list[Row]:
    where = []
    if scope_id:
        where.append(ontology_systems.c.scope_id == scope_id)
    if status:
        where.append(ontology_systems.c.status == status)
    return await tx.all(
        tx.select(ontology_systems, *where).order_by(
            ontology_systems.c.scope_type,
            ontology_systems.c.scope_id,
            ontology_systems.c.system_kind,
        )
    )


async def list_edges(
    tx: Tx,
    *,
    from_key: str | None = None,
    relation: str | None = None,
    status: str | None = None,
) -> list[Row]:
    where = []
    if from_key:
        where.append(ontology_edges.c.from_key == from_key)
    if relation:
        where.append(ontology_edges.c.relation == relation)
    if status:
        where.append(ontology_edges.c.status == status)
    return await tx.all(
        tx.select(ontology_edges, *where).order_by(
            ontology_edges.c.from_key, ontology_edges.c.relation, ontology_edges.c.id
        )
    )


async def upsert_predicate(
    tx: Tx,
    data: PredicateIn | dict[str, Any],
    *,
    services: Any = None,
    certified_by: str | None = None,
    preserve_certified: bool = False,
) -> Row:
    parsed = data if isinstance(data, PredicateIn) else PredicateIn.model_validate(data)
    now = _now(services)
    slug = parsed.slug.strip()
    values = {
        "organisation_id": tx.org,
        "slug": slug,
        "value_type": parsed.value_type,
        "allowed_values": _scrub_obj(services, parsed.allowed_values),
        "resolver_kind": parsed.resolver_kind,
        "resolver_spec": _scrub_obj(services, parsed.resolver_spec),
        "scope_level": parsed.scope_level,
        "visibility": parsed.visibility,
        "status": parsed.status,
        "evidence": _scrub_obj(services, parsed.evidence),
        "certified_by": certified_by if parsed.status == "certified" else None,
        "certified_at": now if parsed.status == "certified" else None,
        "updated_at": now,
    }
    stmt = (
        pg_insert(ontology_predicates)
        .values(**values, created_at=now)
        .on_conflict_do_update(
            constraint="uq_ontology_predicates_org_slug",
            set_={k: v for k, v in values.items() if k not in ("organisation_id", "slug")},
            where=ontology_predicates.c.status.not_in(_protected_statuses(preserve_certified)),
        )
        .returning(ontology_predicates)
    )
    row = await tx.first(stmt)
    if row is None:
        return await tx.one(tx.select(ontology_predicates, ontology_predicates.c.slug == slug))
    _invalidate(tx)
    return row


async def upsert_system(
    tx: Tx,
    data: SystemIn | dict[str, Any],
    *,
    services: Any = None,
    certified_by: str | None = None,
    preserve_certified: bool = False,
) -> Row:
    parsed = data if isinstance(data, SystemIn) else SystemIn.model_validate(data)
    now = _now(services)
    vendor_id = parsed.preferred_vendor_id
    if vendor_id is None and parsed.preferred_vendor_name:
        vrow = await tx.first(tx.select(vendors, vendors.c.name == parsed.preferred_vendor_name))
        if vrow:
            vendor_id = int(vrow["id"])

    values = {
        "organisation_id": tx.org,
        "scope_type": parsed.scope_type,
        "scope_id": parsed.scope_id,
        "system_kind": parsed.system_kind,
        "owner_party": parsed.owner_party,
        "owner_ref": _scrub_obj(services, parsed.owner_ref),
        "hard_no_touch": parsed.hard_no_touch,
        "preferred_trade": parsed.preferred_trade,
        "preferred_vendor_id": vendor_id,
        "attributes": _scrub_obj(services, parsed.attributes),
        "status": parsed.status,
        "evidence": _scrub_obj(services, parsed.evidence),
        "certified_by": certified_by if parsed.status == "certified" else None,
        "certified_at": now if parsed.status == "certified" else None,
        "updated_at": now,
    }
    stmt = (
        pg_insert(ontology_systems)
        .values(**values, created_at=now)
        .on_conflict_do_update(
            constraint="uq_ontology_systems_scope_kind",
            set_={
                k: v
                for k, v in values.items()
                if k not in ("organisation_id", "scope_type", "scope_id", "system_kind")
            },
            where=ontology_systems.c.status.not_in(_protected_statuses(preserve_certified)),
        )
        .returning(ontology_systems)
    )
    row = await tx.first(stmt)
    if row is None:
        return await tx.one(
            tx.select(
                ontology_systems,
                ontology_systems.c.scope_type == parsed.scope_type,
                ontology_systems.c.scope_id == parsed.scope_id,
                ontology_systems.c.system_kind == parsed.system_kind,
            )
        )
    _invalidate(tx)
    return row


async def upsert_edge(
    tx: Tx,
    data: EdgeIn | dict[str, Any],
    *,
    services: Any = None,
    certified_by: str | None = None,
    preserve_certified: bool = False,
) -> Row:
    parsed = data if isinstance(data, EdgeIn) else EdgeIn.model_validate(data)
    now = _now(services)
    where = [
        ontology_edges.c.from_key == parsed.from_key,
        ontology_edges.c.relation == parsed.relation,
        ontology_edges.c.to_key == parsed.to_key,
    ]
    if parsed.scope_id is None:
        where.append(ontology_edges.c.scope_id.is_(None))
    else:
        where.append(ontology_edges.c.scope_id == parsed.scope_id)
    existing = await tx.first(tx.select(ontology_edges, *where).with_for_update())
    if existing and existing["status"] in _protected_statuses(preserve_certified):
        return existing

    values = {
        "from_type": parsed.from_type,
        "from_key": parsed.from_key,
        "relation": parsed.relation,
        "to_type": parsed.to_type,
        "to_key": parsed.to_key,
        "scope_type": parsed.scope_type,
        "scope_id": parsed.scope_id,
        "conditions": _scrub_obj(services, parsed.conditions),
        "params": _scrub_obj(services, parsed.params),
        "status": parsed.status,
        "evidence": _scrub_obj(services, parsed.evidence),
        "certified_by": certified_by if parsed.status == "certified" else None,
        "certified_at": now if parsed.status == "certified" else None,
        "updated_at": now,
    }
    if existing:
        row = await tx.set(ontology_edges, existing["id"], **values)
        assert row is not None
    else:
        row = await tx.insert(ontology_edges, {**values, "created_at": now})
    _invalidate(tx)
    return row


async def _settle_waiting_cases(
    tx: Tx,
    services: Any,
    pred_id: int,
    fact_ids: list[int],
    note: str | None,
    *,
    by: str,
    now: datetime,
) -> list[int]:
    """Wake the cases that told a guest "we are finding out" about a now settled fact.

    Each gets a staff note in its session, its hand-overs for those needs cancelled and
    a background turn to answer from the confirmed fact.
    """
    from app.agent import session as sessions
    from app.api.facts import units_for_subject
    from app.db.models import cases, reply_drafts, tickets
    from app.events.envelope import internal
    from app.events.queue import enqueue
    from app.tickets import service as ticket_service

    settled: list[int] = []
    for fact_id in fact_ids:
        fact = await tx.get(facts, fact_id)
        if fact is None:
            continue
        unit_ids = await units_for_subject(tx, fact["subject"])
        conds = [cases.c.unit_id.in_(unit_ids)] if unit_ids else []
        if fact["subject"].startswith("rsv-"):
            conds.append(cases.c.reservation_id == fact["subject"])
        if not conds:
            continue
        open_cases = await tx.all(tx.select(cases, cases.c.status == "open", sa.or_(*conds)))
        value = "(stored securely)" if fact["is_credential"] else fact["value"]
        text = (
            f"Settled by property management: {fact['attribute']} = {value}. "
            + (f"{note.strip().rstrip('.')}. " if note and note.strip() else "")
            + "Earlier 'finding out' replies, promises and hand-overs on this are answered by "
            "this confirmed fact."
        )
        for case in open_cases:
            if case["id"] in settled:
                continue
            drafts = await tx.all(
                tx.select(
                    reply_drafts,
                    reply_drafts.c.case_id == case["id"],
                    reply_drafts.c.audience == "guest",
                    reply_drafts.c.status == "sent",
                )
            )
            need_ids: set[int] = set()
            waiting = False
            for d in drafts:
                brief = d["brief"] or {}
                points = [p for p in brief.get("points") or [] if isinstance(p, dict)]
                finding = [p for p in points if p.get("key") == "unknown_finding_out"]
                if not finding:
                    continue
                waiting = True
                # The needs the "finding out" points answer; a one-need brief answers that one.
                ids = {int(p["need_id"]) for p in finding if p.get("need_id") is not None}
                if not ids and len(brief.get("need_ids") or []) == 1:
                    ids = {int(brief["need_ids"][0])}
                need_ids |= ids
            if not waiting:
                continue
            settled.append(case["id"])
            session = await sessions.ensure(tx, "case", case["id"])
            await sessions.append(services, session["id"], "staff", text=text, tx=tx)
            if need_ids:
                for t in await tx.all(
                    tx.select(
                        tickets,
                        tickets.c.case_id == case["id"],
                        tickets.c.type == "handover",
                        tickets.c.need_id.in_(need_ids),
                        tickets.c.status.in_(OPEN_TICKET_STATUSES),
                    )
                ):
                    try:
                        await ticket_service.transition(tx, services, t, "cancelled", by=by)
                    except ticket_service.TicketError:
                        continue
                    await ticket_service.add_update(
                        tx, t["id"], by=by, kind="note", body={"text": text}, at=now
                    )
            await enqueue(
                tx,
                services,
                internal(
                    "timer",
                    now,
                    {
                        "case_id": case["id"],
                        "reservation_id": case["reservation_id"],
                        "note": "fact certified",
                    },
                    text + " If the guest was already told, finish_turn.",
                    queue="background",
                    dedupe=f"certified:{pred_id}:{case['id']}",
                ),
            )
    return settled


async def _resolve_disputed_predicate_facts(
    tx: Tx,
    services: Any,
    pred: Row,
    body: CertifyIn,
    *,
    by: str,
    now: datetime,
) -> tuple[list[int], list[int]]:
    """Resolve backing conflicting facts and emit knowledge_fixes for losing sources."""
    from app.api.facts import dependent_stays, fix_target, proposed_text
    from app.facts import store as fact_store

    spec = pred["resolver_spec"] or {}
    attr = spec.get("attribute") or pred["slug"].split(".")[-1]
    subject = body.subject or spec.get("subject")

    where = [facts.c.attribute == attr]
    if subject:
        where.append(facts.c.subject == subject)
    fact_rows = await tx.all(tx.select(facts, *where).order_by(facts.c.id))

    winning_val = body.winning_value
    if winning_val is None and "default_value" in spec and spec["default_value"] is not None:
        winning_val = str(spec["default_value"])

    resolved_fact_ids: list[int] = []
    fix_ids: list[int] = []
    today = now.astimezone(BERLIN).date()
    seen_fix_refs: set[str] = set()

    for fact in fact_rows:
        srcs = await fact_store.sources_of(tx, fact["id"])
        chosen_val = winning_val
        if chosen_val is None and body.winning_source_ref:
            match = next((s for s in srcs if s["source_ref"] == body.winning_source_ref), None)
            if match and match["value"] is not None:
                chosen_val = str(match["value"])
        if chosen_val is None and srcs:
            chosen_val = str(srcs[-1]["value"]) if srcs[-1]["value"] is not None else None
        if chosen_val is None:
            continue

        if not fact["is_credential"]:
            await fact_store.resolve(tx, fact["id"], chosen_val, by=by, how="resolved", at=now)
        elif body.winning_source_ref:
            # Credential facts keep their vault handle — never echo plaintext.
            await fact_store.resolve(
                tx,
                fact["id"],
                fact["value"] or f"vault:{fact['subject']}:{attr}",
                by=by,
                how="resolved",
                at=now,
            )
        resolved_fact_ids.append(int(fact["id"]))

        stays = await dependent_stays(tx, fact["subject"], today)
        for s in srcs:
            if body.winning_source_ref and s["source_ref"] == body.winning_source_ref:
                continue
            if (
                not fact["is_credential"]
                and s["value"] is not None
                and s["value"].strip().lower() == chosen_val.strip().lower()
            ):
                continue
            target = await fix_target(tx, s["source_ref"])
            if target is None:
                continue
            seen_fix_refs.add(s["source_ref"])
            prop_txt = proposed_text(
                target["text"],
                old=None if fact["is_credential"] else s["value"],
                new=fact["value"] if fact["is_credential"] else chosen_val,
                is_credential=fact["is_credential"],
                attribute=fact["attribute"],
                on=today,
            )
            row = await tx.insert(
                knowledge_fixes,
                {
                    "source_ref": s["source_ref"],
                    "fact_id": fact["id"],
                    "owner_person": target["owner"],
                    "current_text": target["text"],
                    "proposed_text": prop_txt,
                    "evidence": [
                        {
                            "ontology_predicate_id": pred["id"],
                            "slug": pred["slug"],
                            "losing_source_ref": s["source_ref"],
                            "resolved_by": by,
                            "at": now.isoformat(),
                            "note": body.note,
                        }
                    ],
                    "affected_stays": stays,
                    "status": "pending",
                    "created_at": now,
                },
            )
            fix_ids.append(int(row["id"]))

    # Also emit knowledge_fixes for any losing evidence source_refs attached to the predicate itself.
    for ev in pred["evidence"] or []:
        if not isinstance(ev, dict):
            continue
        ref = ev.get("source_ref")
        if not ref or ref in seen_fix_refs or ref == body.winning_source_ref:
            continue
        if ev.get("stance") == "losing" or (
            winning_val is not None
            and ev.get("value") is not None
            and str(ev.get("value")).strip().lower() != str(winning_val).strip().lower()
        ):
            target = await fix_target(tx, ref)
            if target is None:
                continue
            seen_fix_refs.add(ref)
            prop_txt = proposed_text(
                target["text"],
                old=str(ev.get("value")) if ev.get("value") is not None else None,
                new=str(winning_val or "certified"),
                is_credential=False,
                attribute=attr,
                on=today,
            )
            row = await tx.insert(
                knowledge_fixes,
                {
                    "source_ref": ref,
                    "fact_id": resolved_fact_ids[0] if resolved_fact_ids else None,
                    "owner_person": target["owner"],
                    "current_text": target["text"],
                    "proposed_text": prop_txt,
                    "evidence": [
                        {
                            "ontology_predicate_id": pred["id"],
                            "slug": pred["slug"],
                            "losing_source_ref": ref,
                            "resolved_by": by,
                            "at": now.isoformat(),
                            "note": body.note,
                        }
                    ],
                    "affected_stays": [],
                    "status": "pending",
                    "created_at": now,
                },
            )
            fix_ids.append(int(row["id"]))

    return resolved_fact_ids, fix_ids


async def _unblock_paired_rules(tx: Tx, predicate_id: int) -> list[int]:
    """Re-backtest draft playbook_rules linked to a newly certified predicate."""
    from app.rules.backtest import backtest_rule

    linked = await tx.all(
        tx.select(
            playbook_rules,
            playbook_rules.c.ontology_predicate_id == predicate_id,
            playbook_rules.c.status == "draft",
        ).order_by(playbook_rules.c.id)
    )
    unblocked: list[int] = []
    for r in linked:
        bt = await backtest_rule(tx, dict(r))
        await tx.set(playbook_rules, r["id"], backtest=bt)
        unblocked.append(int(r["id"]))
    return unblocked


async def certify(
    tx: Tx,
    services: Any,
    kind: OntologyKind,
    item_id: int,
    body: CertifyIn,
    *,
    by: str,
) -> dict[str, Any]:
    """Certify or retire an ontology record with cache invalidation, audit log, and side effects."""
    table = TABLE_MAP.get(kind)
    if table is None:
        raise OntologyError("invalid_kind", f"Unknown ontology kind {kind!r}", status=400)
    row = await tx.first(tx.select(table, table.c.id == item_id).with_for_update())
    if row is None:
        raise LookupError(f"ontology_{kind}")

    now = _now(services)
    was_disputed = row["status"] == "disputed"

    updates: dict[str, Any] = {"updated_at": now}
    allowed_patch = PATCHABLE_FIELDS[kind]
    patched_keys: list[str] = []
    for k, v in (body.patch or {}).items():
        if k in allowed_patch:
            updates[k] = _scrub_obj(services, v)
            patched_keys.append(k)

    if patched_keys:
        schema_cls = {"predicate": PredicateIn, "system": SystemIn, "edge": EdgeIn}[kind]
        candidate = {**dict(row), **updates}
        try:
            schema_cls.model_validate(candidate)
        except ValidationError as exc:
            first_msg = (
                exc.errors()[0].get("msg", "invalid patch") if exc.errors() else "invalid patch"
            )
            raise OntologyError(
                "invalid_patch", f"Invalid patch for ontology_{kind}: {first_msg}", status=422
            ) from exc

    if body.action == "certify":
        if row["status"] == "retired":
            raise OntologyError(
                "already_retired", "Retired records cannot be certified", status=409
            )
        updates["status"] = "certified"
        updates["certified_by"] = by
        updates["certified_at"] = now
        if kind == "predicate" and body.winning_value is not None:
            spec = dict(updates.get("resolver_spec") or row["resolver_spec"] or {})
            spec["default_value"] = _scrub_obj(services, body.winning_value)
            updates["resolver_spec"] = spec
    else:
        updates["status"] = "retired"

    updated = await tx.set(table, item_id, **updates)
    assert updated is not None
    _invalidate(tx)

    resolved_fact_ids: list[int] = []
    knowledge_fix_ids: list[int] = []
    unblocked_rule_ids: list[int] = []

    if body.action == "certify" and kind == "predicate":
        if was_disputed or body.winning_value is not None or body.winning_source_ref is not None:
            resolved_fact_ids, knowledge_fix_ids = await _resolve_disputed_predicate_facts(
                tx, services, updated, body, by=by, now=now
            )
            if was_disputed and resolved_fact_ids:
                await _settle_waiting_cases(
                    tx, services, item_id, resolved_fact_ids, body.note, by=by, now=now
                )
        unblocked_rule_ids = await _unblock_paired_rules(tx, item_id)

    # Audit log to ClickHouse decision_log
    if services and getattr(services, "analytics", None):
        services.analytics.log(
            "decision_log",
            {
                "session_id": 0,
                "at": now,
                "decision_id": item_id,
                "case_id": 0,
                "tool": f"ontology.{body.action}",
                "lane": "admin",
                "rule_ids": unblocked_rule_ids,
                "level": "allow",
                "verdict": body.action,
                "decided": f"{kind}:{item_id}",
                "policy_version": "ontology",
                "actor": by,
            },
        )

    if services and getattr(services, "bus", None):
        tx.after_commit(
            lambda: services.bus.publish(
                f"ontology.{body.action}",
                item_id,
                f"ontology {kind} {item_id} {body.action}d by {by}",
                now,
                Audience(),
            )
        )

    return {
        "kind": kind,
        "item": dict(updated),
        "resolved_fact_ids": resolved_fact_ids,
        "knowledge_fix_ids": knowledge_fix_ids,
        "unblocked_rule_ids": unblocked_rule_ids,
    }


async def seed_ontology(
    tx: Tx, services: Any = None, seed_path: Path | None = None
) -> dict[str, int]:
    """Deterministically load backend/config/ontology.seed.json (idempotent per org)."""
    path = seed_path or SEED_PATH
    if not path.exists():
        return {"predicates": 0, "systems": 0, "edges": 0}
    raw = json.loads(path.read_text())
    counts = {"predicates": 0, "systems": 0, "edges": 0}
    for p in raw.get("predicates") or []:
        cby = p.get("certified_by") or ("seed" if p.get("status") == "certified" else None)
        await upsert_predicate(tx, p, services=services, certified_by=cby)
        counts["predicates"] += 1
    for s in raw.get("systems") or []:
        cby = s.get("certified_by") or ("seed" if s.get("status") == "certified" else None)
        await upsert_system(tx, s, services=services, certified_by=cby)
        counts["systems"] += 1
    for e in raw.get("edges") or []:
        cby = e.get("certified_by") or ("seed" if e.get("status") == "certified" else None)
        await upsert_edge(tx, e, services=services, certified_by=cby)
        counts["edges"] += 1
    _invalidate(tx)
    return counts
