"""Tier-0 deterministic grounding cache, inheritance lookup, cascades, and assist signals.

Safety invariant: ONLY ``certified`` ontology rows drive Gate hard rules, Rule-lane
snapshots/evaluation, or Tier-0 ticket cascades. ``draft`` and ``disputed`` rows never
auto-act; ``disputed`` rows surface as warnings in the Layer-2 Assist Panel and Admin queue.

Design note: a model can propose ontology rows quickly, but only rows a person certified
drive rules or cascades, and disputed rows are shown to staff as warnings instead of
acted on. The ontology is therefore only as complete as what has been certified so far.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from app.db.models import (
    OPEN_TICKET_STATUSES,
    cases,
    faults,
    impacts,
    ontology_edges,
    ontology_predicates,
    ontology_systems,
    reservations,
    tickets,
    units,
)
from app.db.session import Row, Tx

SCOPE_ORDER = ("unit", "building", "property", "city")
SYSTEM_FALLBACK_KINDS: dict[str, tuple[str, ...]] = {
    "heating": ("heating", "boiler"),
    "hot_water": ("hot_water", "boiler", "heating"),
    "boiler": ("boiler", "heating"),
}


@dataclass
class OntologyCache:
    certified_predicates: dict[str, dict[str, Any]] = field(default_factory=dict)
    disputed_predicates: list[dict[str, Any]] = field(default_factory=list)
    certified_systems: list[dict[str, Any]] = field(default_factory=list)
    disputed_systems: list[dict[str, Any]] = field(default_factory=list)
    certified_edges: list[dict[str, Any]] = field(default_factory=list)
    disputed_edges: list[dict[str, Any]] = field(default_factory=list)


_CACHE: dict[UUID, OntologyCache] = {}


def invalidate(org_id: UUID | None = None) -> None:
    """Drop cached ontology definitions for one organisation or all organisations."""
    if org_id is None:
        _CACHE.clear()
    else:
        _CACHE.pop(org_id, None)


def cached_predicates(org_id: UUID | None = None) -> dict[str, dict[str, Any]]:
    """Return certified predicates from the warm in-memory cache without DB I/O."""
    if org_id is not None:
        entry = _CACHE.get(org_id)
        return dict(entry.certified_predicates) if entry else {}
    out: dict[str, dict[str, Any]] = {}
    for entry in _CACHE.values():
        out.update(entry.certified_predicates)
    return out


async def get_cache(tx: Tx) -> OntologyCache:
    cached = _CACHE.get(tx.org)
    if cached is not None:
        return cached
    preds = await tx.all(
        tx.select(
            ontology_predicates,
            ontology_predicates.c.status.in_(("certified", "disputed")),
        ).order_by(ontology_predicates.c.id)
    )
    syss = await tx.all(
        tx.select(
            ontology_systems,
            ontology_systems.c.status.in_(("certified", "disputed")),
        ).order_by(ontology_systems.c.id)
    )
    edgs = await tx.all(
        tx.select(
            ontology_edges,
            ontology_edges.c.status.in_(("certified", "disputed")),
        ).order_by(ontology_edges.c.id)
    )
    entry = OntologyCache(
        certified_predicates={p["slug"]: dict(p) for p in preds if p["status"] == "certified"},
        disputed_predicates=[dict(p) for p in preds if p["status"] == "disputed"],
        certified_systems=[dict(s) for s in syss if s["status"] == "certified"],
        disputed_systems=[dict(s) for s in syss if s["status"] == "disputed"],
        certified_edges=[dict(e) for e in edgs if e["status"] == "certified"],
        disputed_edges=[dict(e) for e in edgs if e["status"] == "disputed"],
    )
    _CACHE[tx.org] = entry
    return entry


async def certified_predicates(tx: Tx) -> dict[str, dict[str, Any]]:
    return dict((await get_cache(tx)).certified_predicates)


async def certified_observation_predicates(tx: Tx) -> dict[str, list[Any]]:
    cache = await get_cache(tx)
    out: dict[str, list[Any]] = {}
    for slug, pred in cache.certified_predicates.items():
        if pred.get("resolver_kind") == "observation_enum":
            vals = pred.get("allowed_values")
            if vals:
                out[slug] = list(vals)
            elif pred.get("value_type") == "bool":
                out[slug] = [True, False]
    return out


def _unit_scopes(unit: Row | dict[str, Any] | None) -> list[tuple[str, str]]:
    if not unit:
        return []
    pairs = [
        ("unit", unit.get("resource_id")),
        ("building", unit.get("building_id")),
        ("property", unit.get("property_id")),
        ("city", unit.get("city_id")),
    ]
    return [(st, sid) for st, sid in pairs if sid]


def _coerce_typed(val: Any, value_type: str) -> Any:
    if val is None or val == "unknown":
        return "unknown"
    if value_type == "bool":
        if isinstance(val, bool):
            return val
        low = str(val).strip().lower()
        if low in ("true", "yes", "1"):
            return True
        if low in ("false", "no", "0"):
            return False
        return "unknown"
    if value_type in ("number", "duration"):
        if isinstance(val, int | float) and not isinstance(val, bool):
            return val
        try:
            s = str(val).strip()
            return float(s) if "." in s else int(s)
        except ValueError:
            return "unknown"
    return val


def _extract_path(data: Any, path: str) -> Any:
    cur = data
    for part in path.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return None
    return cur


def resolve_snapshot_fact(
    predicate: dict[str, Any], facts: dict[str, Any], property_id: str | None
) -> Any:
    spec = predicate["resolver_spec"]
    fact_name = spec.get("fact")
    if property_id and spec.get("subject") == property_id and isinstance(fact_name, str):
        return _coerce_typed(facts.get(fact_name), predicate["value_type"])
    return "unknown"


async def resolve_predicates(
    tx: Tx,
    *,
    unit: Row | None,
    rsv_id: str | None,
    db_facts: dict[str, dict[str, Any]],
    observations: dict[str, Any] | None = None,
    snapshot_facts: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Resolve all CERTIFIED ontology predicates into typed FactSnapshot entries (Tier-0)."""
    cache = await get_cache(tx)
    if not cache.certified_predicates:
        return {}
    obs = observations or {}
    scopes = {sid for _, sid in _unit_scopes(unit)}
    if rsv_id:
        scopes.add(rsv_id)
    out: dict[str, Any] = {}

    for slug, pred in cache.certified_predicates.items():
        kind = pred.get("resolver_kind") or "fact_store"
        spec = pred.get("resolver_spec") or {}
        vtype = pred.get("value_type") or "text"

        # Optional subject filter on predicate spec
        spec_subject = spec.get("subject")
        if spec_subject and spec_subject not in scopes:
            continue

        if kind == "core_code":
            continue
        if kind == "snapshot_fact":
            out[slug] = resolve_snapshot_fact(
                pred, snapshot_facts or {}, unit["property_id"] if unit else None
            )
        elif kind == "observation_enum":
            if slug in obs and obs[slug] is not None and obs[slug] != "unknown":
                out[slug] = _coerce_typed(obs[slug], vtype)
            elif "default_value" in spec:
                out[slug] = _coerce_typed(spec["default_value"], vtype)
            else:
                out[slug] = "unknown"
        elif kind == "unit_field":
            if unit is None:
                out[slug] = "unknown"
                continue
            path = spec.get("path") or ""
            raw_val = _extract_path(unit.get("raw") or {}, path) if path else None
            if raw_val is None and path in unit:
                raw_val = unit.get(path)
            if spec.get("nonzero_bool"):
                try:
                    out[slug] = bool(raw_val and float(raw_val) > 0)
                except (TypeError, ValueError):
                    out[slug] = False
            else:
                out[slug] = _coerce_typed(raw_val, vtype)
        elif kind == "fact_store":
            attr = spec.get("attribute") or slug.split(".")[-1]
            entry = db_facts.get(slug) or db_facts.get(attr)
            if entry is None:
                if "default_value" in spec:
                    out[slug] = _coerce_typed(spec["default_value"], vtype)
                else:
                    out[slug] = "unknown"
            elif vtype == "fact_status":
                out[slug] = entry.get("status", "unknown")
            elif entry.get("status") == "confirmed":
                out[slug] = _coerce_typed(entry.get("value"), vtype)
            else:
                out[slug] = "unknown"
    return out


async def system_owner(tx: Tx, unit_id: str | None, system_kind: str) -> dict[str, Any] | None:
    """Resolve certified system ownership via unit -> building -> property -> city inheritance.

    Returns the most specific certified row, or ``None`` if no certified row exists.
    When querying ``heating`` or ``hot_water``, a more specific unit-level ``boiler``
    overrides a building-level ``heating`` row (e.g. Back Building Loft 31 Vaillant boiler
    vs Front Building HV Brandl central heating).
    """
    if not unit_id:
        return None
    unit = await tx.get(units, unit_id)
    if unit is None:
        return None
    cache = await get_cache(tx)
    if not cache.certified_systems:
        return None

    scopes = _unit_scopes(unit)
    kinds = SYSTEM_FALLBACK_KINDS.get(system_kind, (system_kind,))

    # Walk from most specific scope (unit) to least specific (city).
    for scope_type, scope_id in scopes:
        for k in kinds:
            for row in cache.certified_systems:
                if (
                    row["scope_type"] == scope_type
                    and row["scope_id"] == scope_id
                    and row["system_kind"] == k
                ):
                    return {
                        **row,
                        "inherited_from": f"{scope_type}:{scope_id}",
                        "matched_kind": k,
                    }
    return None


async def edges_for(
    tx: Tx,
    *,
    from_key: str | None = None,
    relation: str | None = None,
    unit: Row | dict[str, Any] | None = None,
    include_disputed: bool = False,
) -> list[dict[str, Any]]:
    """Return matching certified edges (with optional scope filtering for a unit)."""
    cache = await get_cache(tx)
    pool = list(cache.certified_edges)
    if include_disputed:
        pool.extend(cache.disputed_edges)
    scope_set = set(_unit_scopes(unit))
    out: list[dict[str, Any]] = []
    for e in pool:
        if from_key and e["from_key"] != from_key:
            continue
        if relation and e["relation"] != relation:
            continue
        if e.get("scope_type") and e.get("scope_id"):
            if unit is not None and (e["scope_type"], e["scope_id"]) not in scope_set:
                continue
        out.append(dict(e))
    return out


async def effective_unit_graph(tx: Tx, unit_id: str) -> dict[str, Any] | None:
    """Full inherited operational graph for one flat (used by Admin UI, Assist Panel, MCP)."""
    unit = await tx.get(units, unit_id)
    if unit is None:
        return None
    cache = await get_cache(tx)
    scopes = _unit_scopes(unit)
    scope_set = set(scopes)
    scope_ids = {sid for _, sid in scopes}

    # Resolve effective certified system per system_kind (most specific scope wins).
    effective_systems: dict[str, dict[str, Any]] = {}
    for scope_type, scope_id in scopes:
        for s in cache.certified_systems:
            if s["scope_type"] == scope_type and s["scope_id"] == scope_id:
                kind = s["system_kind"]
                if kind not in effective_systems:
                    effective_systems[kind] = {**s, "inherited_from": f"{scope_type}:{scope_id}"}

    disputed_systems = [
        dict(s) for s in cache.disputed_systems if (s["scope_type"], s["scope_id"]) in scope_set
    ]

    # Applicable predicates (global or matching this unit's scope chain)
    def _pred_matches(p: dict[str, Any]) -> bool:
        subj = (p.get("resolver_spec") or {}).get("subject")
        return not subj or subj in scope_ids

    cert_preds = [dict(p) for p in cache.certified_predicates.values() if _pred_matches(p)]
    disp_preds = [dict(p) for p in cache.disputed_predicates if _pred_matches(p)]

    cert_edges = await edges_for(tx, unit=unit, include_disputed=False)
    disp_edges = [
        dict(e)
        for e in cache.disputed_edges
        if not e.get("scope_id") or (e["scope_type"], e["scope_id"]) in scope_set
    ]

    return {
        "unit_id": unit_id,
        "unit_name": unit["name"],
        "scopes": [{"scope_type": st, "scope_id": sid} for st, sid in scopes],
        "systems": list(effective_systems.values()),
        "disputed_systems": disputed_systems,
        "predicates": cert_preds,
        "disputed_predicates": disp_preds,
        "edges": cert_edges,
        "disputed_edges": disp_edges,
    }


async def disputed_fact_attrs(tx: Tx, scope_ids: list[str] | set[str]) -> dict[str, dict[str, Any]]:
    """Fact attributes whose ontology predicate is disputed for this scope chain.

    Only fact_store predicates count, and only when they name no subject or one in
    ``scope_ids``. Returns {attribute: predicate}.
    """
    cache = await get_cache(tx)
    scopes = set(scope_ids)
    out: dict[str, dict[str, Any]] = {}
    for p in cache.disputed_predicates:
        if (p.get("resolver_kind") or "fact_store") != "fact_store":
            continue
        spec = p.get("resolver_spec") or {}
        subj = spec.get("subject")
        if subj and subj not in scopes:
            continue
        out[spec.get("attribute") or p["slug"].split(".")[-1]] = p
    return out


async def _scope_unit_ids(tx: Tx, unit: Row | None, target_scope: str) -> list[str]:
    if unit is None:
        return []
    if target_scope == "unit":
        return [unit["resource_id"]]
    if target_scope == "building" and unit["building_id"]:
        return list(
            await tx.scalars(
                tx.select_cols(units, units.c.resource_id).where(
                    units.c.building_id == unit["building_id"]
                )
            )
        )
    if target_scope == "property" and unit["property_id"]:
        return list(
            await tx.scalars(
                tx.select_cols(units, units.c.resource_id).where(
                    units.c.property_id == unit["property_id"]
                )
            )
        )
    return [unit["resource_id"]]


async def run_cascades(
    tx: Tx,
    services: Any,
    *,
    from_key: str,
    unit_id: str | None = None,
    reservation_id: str | None = None,
    case_id: int | None = None,
    fault_id: int | None = None,
) -> list[dict[str, Any]]:
    """Execute Tier-0 deterministic cascades for a certified ontology ``from_key``.

    Never calls an LLM. Only ``certified`` edges execute.
    """
    unit = await tx.get(units, unit_id) if unit_id else None
    matched = await edges_for(tx, from_key=from_key, unit=unit, include_disputed=False)
    if not matched:
        return []

    from app.ranking.score import rank_linked
    from app.stays.changes import hold_scheduled_messages
    from app.tickets import service as ticket_service

    now = services.now()
    effects: list[dict[str, Any]] = []
    rerank_cases: set[int] = set()
    rerank_faults: set[int] = set()

    for edge in matched:
        rel = edge["relation"]
        to_key = edge["to_key"]
        params = edge.get("params") or {}

        if rel == "blocks_ticket":
            target_kind = to_key.removeprefix("ticket:")
            where = [tickets.c.status.in_(("open", "offered", "accepted"))]
            if unit_id:
                where.append(tickets.c.unit_id == unit_id)
            elif reservation_id:
                where.append(tickets.c.reservation_id == reservation_id)
            else:
                continue
            rows = await tx.all(tx.select(tickets, *where))
            for t in rows:
                hay = f"{t['goal_key'] or ''} {t['title'] or ''} {t['trade'] or ''}".lower()
                if target_kind.replace("_", " ") in hay or target_kind in hay:
                    await ticket_service.transition(tx, services, t, "on_hold", by="ontology")
                    await ticket_service.add_update(
                        tx,
                        t["id"],
                        by="ontology",
                        kind="cascade_hold",
                        body={
                            "edge_id": edge["id"],
                            "from_key": from_key,
                            "reason": params.get("reason")
                            or f"Held by certified ontology edge {from_key} -> {to_key}",
                        },
                        at=now,
                    )
                    effects.append(
                        {
                            "edge_id": edge["id"],
                            "relation": rel,
                            "ticket_id": t["id"],
                            "action": "held",
                        }
                    )

        elif rel == "mutates_ticket":
            target_kind = to_key.removeprefix("ticket:")
            where = [tickets.c.status.in_(OPEN_TICKET_STATUSES)]
            if reservation_id:
                where.append(tickets.c.reservation_id == reservation_id)
            elif unit_id:
                where.append(tickets.c.unit_id == unit_id)
            else:
                continue
            rows = await tx.all(tx.select(tickets, *where))
            for t in rows:
                hay = f"{t['goal_key'] or ''} {t['title'] or ''}".lower()
                if target_kind.replace("_", " ") in hay or target_kind in hay:
                    await ticket_service.add_update(
                        tx,
                        t["id"],
                        by="ontology",
                        kind="cascade_mutate",
                        body={
                            "edge_id": edge["id"],
                            "from_key": from_key,
                            "note": params.get("note")
                            or f"Ticket flagged by certified cascade {from_key}",
                        },
                        at=now,
                    )
                    effects.append(
                        {
                            "edge_id": edge["id"],
                            "relation": rel,
                            "ticket_id": t["id"],
                            "action": "flagged",
                        }
                    )

        elif rel == "holds_message":
            category = to_key.removeprefix("message:")
            rsv_ids: list[str] = []
            if reservation_id:
                rsv_ids.append(reservation_id)
            elif unit_id:
                rsv_rows = await tx.all(
                    tx.select(
                        reservations,
                        reservations.c.unit_id == unit_id,
                        reservations.c.lifecycle_state.in_(
                            ("booked", "confirmed", "pre_checkin", "during_stay")
                        ),
                    )
                )
                rsv_ids.extend(r["resource_id"] for r in rsv_rows)
            held_all: list[int] = []
            for rid in rsv_ids:
                held = await hold_scheduled_messages(
                    tx,
                    services,
                    rid,
                    reason=params.get("reason") or f"Held by ontology edge {from_key}",
                    category=category,
                )
                held_all.extend(held)
            if held_all:
                effects.append(
                    {
                        "edge_id": edge["id"],
                        "relation": rel,
                        "message_ids": held_all,
                        "category": category,
                    }
                )

        elif rel == "spawns_ticket" and unit_id:
            target_kind = to_key.removeprefix("ticket:")
            gk = f"ontology:{target_kind}:{unit_id}"
            title = params.get("title") or f"{target_kind.replace('_', ' ').title()} ({unit_id})"
            t_row, created = await ticket_service.create(
                tx,
                services,
                type="job",
                title=title,
                owner_type=params.get("owner_type") or "team",
                owner_ref=params.get("owner_ref") or "property_management_de",
                case_id=case_id,
                fault_id=fault_id,
                unit_id=unit_id,
                reservation_id=reservation_id,
                brief={"body": params.get("body") or title, "ontology_edge_id": edge["id"]},
                trade=params.get("trade"),
                goal_key=gk,
                proof_type=params.get("proof_type") or "staff_note",
            )
            effects.append(
                {
                    "edge_id": edge["id"],
                    "relation": rel,
                    "ticket_id": t_row["id"],
                    "created": created,
                }
            )

        elif rel in ("impacts_scope", "re_ranks_scope"):
            scope_target = to_key.removeprefix("scope:")
            uids = await _scope_unit_ids(tx, unit, scope_target)
            if uids:
                open_cases = await tx.all(
                    tx.select(cases, cases.c.unit_id.in_(uids), cases.c.status == "open")
                )
                for c in open_cases:
                    rerank_cases.add(int(c["id"]))
            if fault_id:
                rerank_faults.add(fault_id)
                imps = await tx.all(tx.select(impacts, impacts.c.fault_id == fault_id))
                for imp in imps:
                    if imp["case_id"]:
                        rerank_cases.add(int(imp["case_id"]))
            elif unit is not None:
                scope_ids = [
                    s for s in (unit["resource_id"], unit["building_id"], unit["property_id"]) if s
                ]
                if scope_ids:
                    for fl in await tx.all(
                        tx.select(
                            faults, faults.c.scope_id.in_(scope_ids), faults.c.status == "open"
                        )
                    ):
                        rerank_faults.add(int(fl["id"]))
            effects.append(
                {
                    "edge_id": edge["id"],
                    "relation": rel,
                    "scope": scope_target,
                    "unit_count": len(uids),
                }
            )

    for cid in sorted(rerank_cases):
        await rank_linked(tx, services, case_id=cid)
    for fid in sorted(rerank_faults):
        await rank_linked(tx, services, fault_id=fid)

    return effects


async def assist_signals(
    tx: Tx,
    unit: Row | None,
    *,
    fault_families: list[str] | None = None,
    symptoms: list[str] | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """Return Layer-2 Assist Panel items: disputed warnings, never_guest_action guardrails, contacts."""
    cache = await get_cache(tx)
    scopes = _unit_scopes(unit)
    scope_set = set(scopes)
    scope_ids = {sid for _, sid in scopes}

    warnings: list[dict[str, Any]] = []
    contacts: list[dict[str, Any]] = []

    # 1. Disputed predicates touching this unit's scope chain or org-wide policies
    for p in cache.disputed_predicates:
        spec = p.get("resolver_spec") or {}
        subj = spec.get("subject")
        if subj and scope_ids and subj not in scope_ids:
            continue
        if not subj and p.get("scope_level") not in ("org", "property", "city"):
            continue
        warnings.append(
            {
                "key": f"ontology_disputed:predicate:{p['id']}",
                "text": f"Disputed policy/fact in ontology: {p['slug']}",
                "why": spec.get("conflict_summary")
                or "Conflicting sources detected; certify in Ontology Studio before acting.",
                "ontology_kind": "predicate",
                "ontology_id": p["id"],
                "source_refs": [
                    {"type": ev.get("source_type", "ontology"), "ref": ev.get("source_ref", "")}
                    for ev in (p.get("evidence") or [])
                    if isinstance(ev, dict)
                ],
            }
        )

    # 2. Disputed systems touching this unit
    for s in cache.disputed_systems:
        if scope_set and (s["scope_type"], s["scope_id"]) not in scope_set:
            continue
        warnings.append(
            {
                "key": f"ontology_disputed:system:{s['id']}",
                "text": f"Disputed system ownership: {s['system_kind']} ({s['scope_id']})",
                "why": "System owner is disputed; verify in Ontology Studio before dispatching.",
                "ontology_kind": "system",
                "ontology_id": s["id"],
                "source_refs": [
                    {"type": ev.get("source_type", "ontology"), "ref": ev.get("source_ref", "")}
                    for ev in (s.get("evidence") or [])
                    if isinstance(ev, dict)
                ],
            }
        )

    # 3. Certified never_guest_action guardrails matching symptoms/faults or unit scope
    wanted_keys = {f"fault:{f}" for f in (fault_families or []) if f} | {
        f"symptom:{s}" for s in (symptoms or []) if s
    }
    for e in cache.certified_edges:
        if e["relation"] != "never_guest_action":
            continue
        if e.get("scope_id") and scope_set and (e["scope_type"], e["scope_id"]) not in scope_set:
            continue
        if wanted_keys and e["from_key"] not in wanted_keys and not e.get("scope_id"):
            continue
        params = e.get("params") or {}
        warnings.append(
            {
                "key": f"ontology_guardrail:edge:{e['id']}",
                "text": f"Never instruct guest to {e['to_key'].replace('_', ' ')} ({e['from_key']})",
                "why": params.get("reason")
                or "Certified safety guardrail from operational ontology.",
                "ontology_kind": "edge",
                "ontology_id": e["id"],
                "source_refs": [
                    {"type": ev.get("source_type", "ontology"), "ref": ev.get("source_ref", "")}
                    for ev in (e.get("evidence") or [])
                    if isinstance(ev, dict)
                ],
            }
        )

    # 4. Certified inherited system contacts (e.g., HV Brandl emergency phone)
    seen_kinds: set[str] = set()
    for scope_type, scope_id in scopes:
        for s in cache.certified_systems:
            if s["scope_type"] == scope_type and s["scope_id"] == scope_id:
                if s["system_kind"] in seen_kinds:
                    continue
                seen_kinds.add(s["system_kind"])
                attrs = s.get("attributes") or {}
                if s.get("owner_ref") or attrs.get("emergency_phone"):
                    contacts.append(
                        {
                            "key": f"ontology_system:{s['id']}",
                            "kind": "ontology_system",
                            "system_kind": s["system_kind"],
                            "owner_party": s["owner_party"],
                            "owner_ref": s.get("owner_ref"),
                            "hard_no_touch": bool(s.get("hard_no_touch")),
                            "emergency_phone": attrs.get("emergency_phone"),
                            "text": (
                                f"Certified {s['system_kind']} owner: {s.get('owner_ref') or s['owner_party']}"
                                + (
                                    f" (emergency: {attrs['emergency_phone']})"
                                    if attrs.get("emergency_phone")
                                    else ""
                                )
                                + (
                                    " — HARD NO TOUCH for Arbio/vendors"
                                    if s.get("hard_no_touch")
                                    else ""
                                )
                            ),
                            "source_refs": [{"type": "ontology_system", "ref": str(s["id"])}],
                        }
                    )

    return {"warnings": warnings, "contacts": contacts}
