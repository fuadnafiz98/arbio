"""Stage 1 — Discover: extract draft & disputed ontology items from scrubbed pack sources.

Uses Gemini Tier 3 via ``services.llm.ask(3, ...)`` (cache-aware, ``temperature=0.0``,
``seed=42``, ClickHouse ``llm_calls`` logged) with a deterministic offline extractor so
discovery always works cleanly in replay/offline/test mode and never leaks raw secrets.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from app.db.models import emails, facts, knowledge, units
from app.db.session import Tx
from app.llm.types import ModelOutput, Prompt, Turn
from app.ontology import store as ontology_store
from app.ontology.schema import DiscoveryBundle, EdgeIn, PredicateIn, SystemIn

HOW_WE_WORK_CANDIDATES = (
    Path(__file__).resolve().parents[3] / "arbio-bbh-2026" / "HOW_WE_WORK.md",
    Path(__file__).resolve().parents[2] / "data" / "pack" / "HOW_WE_WORK.md",
)


def _scrub(services: Any, text: str) -> str:
    redactor = getattr(services, "redactor", None) if services else None
    if redactor is None:
        return text
    cleaned, _ = redactor.scrub(text)
    return cleaned


def _read_how_we_work(services: Any) -> str:
    pack_path = getattr(getattr(services, "settings", None), "pack_path", None)
    candidates = list(HOW_WE_WORK_CANDIDATES)
    if pack_path:
        candidates.insert(0, Path(pack_path).parent / "HOW_WE_WORK.md")
        candidates.insert(0, Path(pack_path) / "HOW_WE_WORK.md")
    for p in candidates:
        if p.exists():
            return _scrub(services, p.read_text())
    return ""


async def _offline_discover(tx: Tx, services: Any, sources: set[str]) -> DiscoveryBundle:
    """Deterministic extractor over scrubbed Postgres pack tables + HOW_WE_WORK.md."""
    predicates: dict[str, PredicateIn] = {}
    systems: dict[tuple[str, str, str], SystemIn] = {}
    edges: dict[tuple[str, str, str], EdgeIn] = {}

    want_all = "all" in sources

    # 1. Units & technical systems
    if want_all or "units" in sources:
        for u in await tx.all(tx.select(units).order_by(units.c.resource_id)):
            tech = (u["raw"].get("profile") or {}).get("technical") or {}
            heating = str(tech.get("heating") or "")
            boiler = str(tech.get("boiler") or "")
            combined = f"{heating} {boiler}"
            bld_id = u["building_id"]
            if bld_id and re.search(
                r"central heating of the building|of the building|\(HV", combined, re.I
            ):
                m_hv = re.search(r"\((HV[^)]+)\)", combined)
                owner_ref = m_hv.group(1).strip() if m_hv else "Building Management"
                systems[("building", bld_id, "heating")] = SystemIn(
                    scope_type="building",
                    scope_id=bld_id,
                    system_kind="heating",
                    owner_party="building_management",
                    owner_ref=owner_ref,
                    hard_no_touch=True,
                    attributes={"source_text": _scrub(services, heating)[:160]},
                    status="draft",
                    evidence=[
                        {
                            "source_type": "unit_record",
                            "source_ref": f"{u['resource_id']}:record",
                            "snippet": _scrub(services, heating)[:160],
                        }
                    ],
                )
            if re.search(r"vaillant|gastherme|electric boiler", combined, re.I):
                is_gas = bool(re.search(r"vaillant|gastherme", combined, re.I))
                systems[("unit", u["resource_id"], "boiler")] = SystemIn(
                    scope_type="unit",
                    scope_id=u["resource_id"],
                    system_kind="boiler",
                    owner_party="owner",
                    hard_no_touch=False,
                    preferred_trade="heating" if is_gas else "plumbing",
                    preferred_vendor_name="Haustechnik Kowalczyk" if is_gas else None,
                    attributes={
                        "model": _scrub(services, boiler or heating)[:120],
                        "guest_can_reset_once": is_gas,
                    },
                    status="draft",
                    evidence=[
                        {
                            "source_type": "unit_record",
                            "source_ref": f"{u['resource_id']}:record",
                            "snippet": _scrub(services, combined)[:160],
                        }
                    ],
                )

    # 2. Knowledge entries (scrubbed in Postgres)
    if want_all or "knowledge" in sources:
        for k in await tx.all(tx.select(knowledge).order_by(knowledge.c.resource_id)):
            body = _scrub(services, k["body"] or "")
            low = body.lower()
            links = k["links"] or []
            first_link = links[0] if links else {}
            if "f28" in low:
                edges[("symptom:boiler_F28", "guest_action", "reset_once")] = EdgeIn(
                    from_type="symptom",
                    from_key="symptom:boiler_F28",
                    relation="guest_action",
                    to_type="action",
                    to_key="reset_once",
                    params={"wait_minutes": 2, "recurs_within_minutes": 60},
                    status="draft",
                    evidence=[
                        {
                            "source_type": "knowledge",
                            "source_ref": k["resource_id"],
                            "snippet": "F28 reset once, wait 2 minutes",
                        }
                    ],
                )
            if "f22" in low or "f75" in low:
                edges[("symptom:boiler_F22_F75", "never_guest_action", "refill_water")] = EdgeIn(
                    from_type="symptom",
                    from_key="symptom:boiler_F22_F75",
                    relation="never_guest_action",
                    to_type="action",
                    to_key="refill_water",
                    params={"reason": "Never let guests refill boiler water pressure on F22/F75."},
                    status="draft",
                    evidence=[
                        {
                            "source_type": "knowledge",
                            "source_ref": k["resource_id"],
                            "snippet": "F22/F75 water pressure — technician only",
                        }
                    ],
                )
            if "no pets" in low and first_link.get("resourceId"):
                predicates["property.pets_allowed"] = PredicateIn(
                    slug="property.pets_allowed",
                    value_type="bool",
                    allowed_values=[True, False],
                    resolver_kind="fact_store",
                    resolver_spec={
                        "attribute": "pets_allowed",
                        "subject": first_link["resourceId"],
                        "conflict_summary": "House manual states no pets; verify against OTA listings.",
                    },
                    scope_level="property",
                    visibility="guest",
                    status="disputed",
                    evidence=[
                        {
                            "source_type": "knowledge",
                            "source_ref": k["resource_id"],
                            "value": "no",
                            "snippet": "House manual forbids pets.",
                        }
                    ],
                )
            if "rotates" in low or "monat" in low or "1st" in low:
                if "door" in (k["title"] or "").lower() and first_link.get("resourceId"):
                    systems[("property", first_link["resourceId"], "building_door")] = SystemIn(
                        scope_type="property",
                        scope_id=first_link["resourceId"],
                        system_kind="building_door",
                        owner_party="building_management",
                        hard_no_touch=True,
                        attributes={"rotates_monthly": "1st_00:00_local"},
                        status="draft",
                        evidence=[
                            {
                                "source_type": "knowledge",
                                "source_ref": k["resource_id"],
                                "snippet": _scrub(services, k["title"] or ""),
                            }
                        ],
                    )

    # 3. Conflicting facts already detected in the pack (e.g. Studio 11 keybox)
    if want_all or "facts" in sources:
        conflicting = await tx.all(tx.select(facts, facts.c.status == "conflicting"))
        for frow in conflicting:
            prefix = (
                "unit"
                if frow["subject"].startswith("unt-")
                else "property"
                if frow["subject"].startswith("prp-")
                else "building"
                if frow["subject"].startswith("bld-")
                else "org"
            )
            slug = f"{prefix}.{frow['attribute']}"
            predicates[slug] = PredicateIn(
                slug=slug,
                value_type="fact_status" if frow["is_credential"] else "text",
                allowed_values=(
                    ["confirmed", "conflicting", "claimed", "unknown"]
                    if frow["is_credential"]
                    else None
                ),
                resolver_kind="fact_store",
                resolver_spec={
                    "attribute": frow["attribute"],
                    "subject": frow["subject"],
                    "conflict_summary": f"Conflicting sources on file for {frow['subject']} {frow['attribute']}.",
                },
                scope_level=prefix,
                visibility="admin" if frow["is_credential"] else frow["visibility"],
                status="disputed",
                evidence=[
                    {
                        "source_type": "fact",
                        "source_ref": f"fact:{frow['id']}",
                        "snippet": f"Conflicting fact ({frow['attribute']}) on {frow['subject']}",
                    }
                ],
            )

    # 4. Emails (e.g. monthly building door code rotation)
    if want_all or "emails" in sources:
        for e in await tx.all(tx.select(emails).order_by(emails.c.received_at)):
            subj = _scrub(services, e["subject"] or "")
            if re.search(r"türcode|door code", subj, re.I) and e["scope_id"]:
                st = (
                    e["scope_type"]
                    if e["scope_type"] in ("city", "property", "building", "unit")
                    else "property"
                )
                systems[(st, e["scope_id"], "building_door")] = SystemIn(
                    scope_type=st,
                    scope_id=e["scope_id"],
                    system_kind="building_door",
                    owner_party="building_management",
                    owner_ref=_scrub(services, e["from_name"] or "Building Management"),
                    hard_no_touch=True,
                    attributes={"rotates_monthly": "1st_00:00_local"},
                    status="draft",
                    evidence=[
                        {
                            "source_type": "email",
                            "source_ref": f"eml:{e['id']}",
                            "snippet": subj[:140],
                        }
                    ],
                )

    # 5. HOW_WE_WORK.md policy contradictions & cascade rules
    if want_all or "how_we_work" in sources:
        doc = _read_how_we_work(services)
        if re.search(r"early check-in is free or paid", doc, re.I):
            predicates["policy.early_checkin_fee"] = PredicateIn(
                slug="policy.early_checkin_fee",
                value_type="enum",
                allowed_values=["free", "paid"],
                resolver_kind="fact_store",
                resolver_spec={
                    "attribute": "early_checkin_fee",
                    "conflict_summary": "HOW_WE_WORK.md §2: pages disagree on whether early check-in is free or paid.",
                },
                scope_level="org",
                visibility="admin",
                status="disputed",
                evidence=[
                    {
                        "source_type": "process",
                        "source_ref": "HOW_WE_WORK.md#2",
                        "snippet": "Our own pages disagree on whether an early check-in is free or paid.",
                    }
                ],
            )
        if re.search(r"disagree on who assigns a repair job", doc, re.I):
            predicates["policy.repair_assignment_owner"] = PredicateIn(
                slug="policy.repair_assignment_owner",
                value_type="enum",
                allowed_values=["guest_comm_de_at", "property_management"],
                resolver_kind="fact_store",
                resolver_spec={
                    "attribute": "repair_assignment_owner",
                    "conflict_summary": "HOW_WE_WORK.md §7: pages disagree on who assigns repair jobs to technicians.",
                },
                scope_level="org",
                visibility="admin",
                status="disputed",
                evidence=[
                    {
                        "source_type": "process",
                        "source_ref": "HOW_WE_WORK.md#7",
                        "snippet": "Our pages disagree on who assigns a repair job to a technician.",
                    }
                ],
            )
        if re.search(r"how long the empty flat stays blocked", doc, re.I):
            predicates["policy.move_approval_order"] = PredicateIn(
                slug="policy.move_approval_order",
                value_type="enum",
                allowed_values=["ge_before_gc", "gc_may_start"],
                resolver_kind="fact_store",
                resolver_spec={
                    "attribute": "move_approval_order",
                    "conflict_summary": "HOW_WE_WORK.md §10: pages disagree on empty-flat block duration and GC/GE move approval order.",
                },
                scope_level="org",
                visibility="admin",
                status="disputed",
                evidence=[
                    {
                        "source_type": "process",
                        "source_ref": "HOW_WE_WORK.md#10",
                        "snippet": "Pages disagree on empty flat block duration and GC vs GE move approval.",
                    }
                ],
            )
        if doc:
            edges[("stay_change:extension", "mutates_ticket", "ticket:departure_clean")] = EdgeIn(
                from_type="stay_change",
                from_key="stay_change:extension",
                relation="mutates_ticket",
                to_type="ticket",
                to_key="ticket:departure_clean",
                params={"note": "Remove or reschedule departure clean when stay extends."},
                status="draft",
                evidence=[{"source_type": "process", "source_ref": "HOW_WE_WORK.md#3"}],
            )
            edges[("stay_change:move", "holds_message", "message:checkin_guide")] = EdgeIn(
                from_type="stay_change",
                from_key="stay_change:move",
                relation="holds_message",
                to_type="message",
                to_key="message:checkin_guide",
                params={"reason": "Hold old check-in guide on reservation move."},
                status="draft",
                evidence=[{"source_type": "process", "source_ref": "HOW_WE_WORK.md#10"}],
            )

    return DiscoveryBundle(
        predicates=list(predicates.values()),
        systems=list(systems.values()),
        edges=list(edges.values()),
    )


async def _build_discovery_prompt(tx: Tx, services: Any, sources: set[str]) -> Prompt:
    chunks: list[str] = []
    want_all = "all" in sources
    if want_all or "how_we_work" in sources:
        doc = _read_how_we_work(services)
        if doc:
            chunks.append(f"## HOW_WE_WORK.md\n{doc[:4000]}")
    if want_all or "knowledge" in sources:
        krows = await tx.all(tx.select(knowledge).order_by(knowledge.c.resource_id))
        k_lines = [
            f"- {k['resource_id']} ({k['title']}): {_scrub(services, k['body'] or '')[:220]}"
            for k in krows[:12]
        ]
        if k_lines:
            chunks.append("## knowledge.json\n" + "\n".join(k_lines))
    if want_all or "units" in sources:
        urows = await tx.all(tx.select(units).order_by(units.c.resource_id))
        u_lines = [
            f"- {u['resource_id']} (bld={u['building_id']}, prp={u['property_id']}): "
            f"{_scrub(services, str((u['raw'].get('profile') or {}).get('technical') or {}))}"
            for u in urows
        ]
        if u_lines:
            chunks.append("## units.json\n" + "\n".join(u_lines))
    if want_all or "emails" in sources:
        erows = await tx.all(tx.select(emails).order_by(emails.c.received_at))
        e_lines = [
            f"- eml:{e['id']} (scope={e['scope_type']}:{e['scope_id']}): {_scrub(services, e['subject'] or '')}"
            for e in erows[:8]
        ]
        if e_lines:
            chunks.append("## emails.json\n" + "\n".join(e_lines))

    return Prompt(
        system=(
            "Extract an operational ontology (predicates, systems, edges) from scrubbed Arbio docs. "
            "Never emit raw credentials or passwords—use vault handles only. "
            "Mark contradictory policies or conflicting facts with status='disputed' and all other "
            "extracted items with status='draft' (never status='certified')."
        ),
        turns=[Turn(role="user", text="\n\n".join(chunks) or "No sources provided.")],
    )


async def run_discover(
    tx: Tx, services: Any, *, sources: list[str] | None = None
) -> dict[str, Any]:
    """Run Gemini Tier-3 discovery (cache-aware) + offline fallback and persist draft/disputed items."""
    src_set = {s.strip().lower() for s in (sources or ["all"]) if s.strip()} or {"all"}
    baseline = await _offline_discover(tx, services, src_set)

    async def offline() -> ModelOutput:
        return ModelOutput(
            text=baseline.model_dump_json(),
            tool_calls=[],
            model="offline-ontology-discover",
            tier=0,
            data=baseline,
        )

    bundle = baseline
    model_used = "offline-ontology-discover"
    if services and getattr(services, "llm", None):
        prompt = await _build_discovery_prompt(tx, services, src_set)
        out = await services.llm.ask(
            3,
            prompt,
            schema=DiscoveryBundle,
            offline=offline,
            purpose="ontology_discover",
        )
        model_used = out.model
        if isinstance(out.data, DiscoveryBundle):
            # Merge LLM output with baseline deterministic detections (keeping all disputes)
            llm_b = out.data
            pred_by_slug = {p.slug: p for p in baseline.predicates}
            for p in llm_b.predicates:
                if p.status == "certified":
                    p.status = "draft"
                pred_by_slug.setdefault(p.slug, p)
            sys_by_key = {(s.scope_type, s.scope_id, s.system_kind): s for s in baseline.systems}
            for s in llm_b.systems:
                if s.status == "certified":
                    s.status = "draft"
                sys_by_key.setdefault((s.scope_type, s.scope_id, s.system_kind), s)
            edge_by_key = {
                (e.from_key, e.relation, e.to_key, e.scope_id): e for e in baseline.edges
            }
            for e in llm_b.edges:
                if e.status == "certified":
                    e.status = "draft"
                edge_by_key.setdefault((e.from_key, e.relation, e.to_key, e.scope_id), e)
            bundle = DiscoveryBundle(
                predicates=list(pred_by_slug.values()),
                systems=list(sys_by_key.values()),
                edges=list(edge_by_key.values()),
            )

    stored = {"predicates": 0, "systems": 0, "edges": 0, "disputed": 0}
    for p in bundle.predicates:
        if p.status == "certified":
            p.status = "draft"
        row = await ontology_store.upsert_predicate(
            tx, p, services=services, preserve_certified=True
        )
        stored["predicates"] += 1
        if row["status"] == "disputed":
            stored["disputed"] += 1
    for s in bundle.systems:
        if s.status == "certified":
            s.status = "draft"
        row = await ontology_store.upsert_system(tx, s, services=services, preserve_certified=True)
        stored["systems"] += 1
        if row["status"] == "disputed":
            stored["disputed"] += 1
    for e in bundle.edges:
        if e.status == "certified":
            e.status = "draft"
        row = await ontology_store.upsert_edge(tx, e, services=services, preserve_certified=True)
        stored["edges"] += 1
        if row["status"] == "disputed":
            stored["disputed"] += 1

    return {"model": model_used, "sources": sorted(src_set), "counts": stored}
