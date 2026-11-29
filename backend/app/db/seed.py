"""Seed PostgreSQL with the demo data pack and operational seed records.

Run via ``make seed`` (or ``uv run python -m app.db.seed``). The seeder is
idempotent: ``load_pack`` clears the configured organisation's rows before
inserting the pack mirror, vendors, playbooks, style examples, scheduled tasks,
and the operational seed records from ``backend/data/seed.json``.
"""

from __future__ import annotations

import argparse
import asyncio
import json
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
import sqlalchemy as sa
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import create_async_engine

from app.db.models import (
    agent_sessions,
    assist_items,
    cases,
    conversations,
    facts,
    faults,
    impacts,
    inventory_items,
    knowledge_fixes,
    messages,
    metadata,
    needs,
    playbook_versions,
    playbooks,
    precedents,
    promises,
    session_messages,
    ticket_links,
    tickets,
    vendor_preferences,
    vendors,
)
from app.db.session import Database, Tx
from app.replay.pack_loader import load_pack
from app.rules import store as rule_store
from app.services import Services, build_services
from app.settings import BACKEND_DIR, Settings
from app.timeutil import to_utc

DEFAULT_SEED_FILE = BACKEND_DIR / "data" / "seed.json"


def _read_seed(seed_file: Path) -> dict[str, Any]:
    return json.loads(seed_file.read_text())


def _ts(value: str | None) -> datetime | None:
    return to_utc(datetime.fromisoformat(value)) if value else None


def _scrub(services: Services, text: str | None) -> str | None:
    if text is None:
        return None
    cleaned, _ = services.redactor.scrub(text)
    return cleaned


async def seed_operational_data(
    tx: Tx, services: Services, seed_file: Path = DEFAULT_SEED_FILE
) -> dict[str, int]:
    """Insert operational seed records (faults, cases, owner approvals, etc.)."""
    data = _read_seed(seed_file)
    seeded_at = _ts(data.get("seeded_at")) or services.now()
    counts: dict[str, int] = {}

    def bump(name: str, n: int = 1) -> None:
        counts[name] = counts.get(name, 0) + n

    playbook_rows = await tx.all(tx.select(playbooks))
    playbook_versions_by_id = {row["id"]: row["active_version_id"] for row in playbook_rows}
    from app.playbooks.schema import Step

    step_ids_by_version: dict[int, list[str]] = {}
    for ver in await tx.all(tx.select(playbook_versions)):
        steps = (ver["body"] or {}).get("steps") or []
        step_ids_by_version[int(ver["id"])] = [
            Step.model_validate(s).step_id(i) for i, s in enumerate(steps)
        ]
    ruleset_seq = await rule_store.current_seq(tx)
    vendor_ids_by_name = {row["name"]: row["id"] for row in await tx.all(tx.select(vendors))}
    fact_ids_by_key = {
        (row["subject"], row["attribute"]): row["id"] for row in await tx.all(tx.select(facts))
    }

    # 1. Faults (impacts are inserted after cases so case_id can be linked).
    fault_ids: dict[str, int] = {}
    deferred_impacts: list[tuple[int, dict[str, Any]]] = []
    for item in data.get("faults") or []:
        f_pb_id = item.get("playbook_id")
        f_pb_ver = playbook_versions_by_id.get(f_pb_id) if f_pb_id else None
        step = item.get("step", 0)
        if isinstance(step, int):
            versions_steps = step_ids_by_version.get(f_pb_ver, [])
            step = versions_steps[step] if 0 <= step < len(versions_steps) else None
        row = await tx.insert(
            faults,
            {
                "kind": item["kind"],
                "scope": item["scope"],
                "scope_id": item["scope_id"],
                "title": _scrub(services, item.get("title")),
                "symptom": _scrub(services, item["symptom"]) or "",
                "family": item.get("family"),
                "owner_party": item.get("owner_party"),
                "owner_team": item.get("owner_team"),
                "eta_at": _ts(item.get("eta_at")),
                "eta_status": item.get("eta_status", "unknown"),
                "claimed_eta_at": _ts(item.get("claimed_eta_at")),
                "effective_from": _ts(item.get("effective_from")),
                "effective_to": _ts(item.get("effective_to")),
                "cost_eur": item.get("cost_eur"),
                "status": item.get("status", "open"),
                "source_ref": item.get("source_ref"),
                "goal_key": item.get("goal_key"),
                "playbook_id": f_pb_id,
                "playbook_version_id": f_pb_ver,
                "ruleset_seq": ruleset_seq if f_pb_id else 0,
                "step": step,
                "lane": item.get("lane") or "constrained",
                "rank_band": item.get("rank_band", 3),
                "rank_score": item.get("rank_score", 0),
                "rank_reasons": item.get("rank_reasons") or [],
                "created_at": _ts(item.get("created_at")) or seeded_at,
                "updated_at": _ts(item.get("updated_at")) or seeded_at,
            },
        )
        fault_ids[item["key"]] = int(row["id"])
        bump("faults")
        for imp in item.get("impacts") or []:
            deferred_impacts.append((int(row["id"]), imp))

    # 2. Cases, needs, promises, assist items, tasks, and timelines.
    case_ids: dict[str, int] = {}
    case_ranks: dict[int, tuple[int, int, list[str]]] = {}
    for item in data.get("cases") or []:
        created_at = _ts(item.get("created_at")) or seeded_at
        c_band = int(item.get("rank_band", 3))
        c_score = int(item.get("rank_score", 0))
        c_reasons = list(item.get("rank_reasons") or [])
        case_row = await tx.insert(
            cases,
            {
                "reservation_id": item.get("reservation_id"),
                "sender_ref": item.get("sender_ref") or item.get("reservation_id"),
                "sender_type": item.get("sender_type", "guest"),
                "unit_id": item.get("unit_id"),
                "title": _scrub(services, item.get("title")),
                "language": item.get("language", "en"),
                "status": item.get("status", "open"),
                "priority": item.get("priority", "normal"),
                "priority_rank": item.get("priority_rank", 50),
                "rank_band": c_band,
                "rank_score": c_score,
                "rank_reasons": c_reasons,
                "ranked_at": seeded_at,
                "mode": item.get("mode", "agent"),
                "behind_person": item.get("behind_person"),
                "behind_person_name": item.get("behind_person_name"),
                "behind_team": item.get("behind_team"),
                "first_reply_due_at": _ts(item.get("first_reply_due_at")),
                "next_update_due_at": _ts(item.get("next_update_due_at")),
                "last_guest_message_at": _ts(item.get("last_guest_message_at")),
                "last_reply_at": _ts(item.get("last_reply_at")),
                "overdue": bool(item.get("overdue", False)),
                "flags": item.get("flags") or [],
                "created_at": created_at,
                "updated_at": _ts(item.get("updated_at")) or seeded_at,
            },
        )
        cid = int(case_row["id"])
        case_ids[item["key"]] = cid
        case_ranks[cid] = (c_band, c_score, c_reasons)
        bump("cases")

        first_need_id: int | None = None
        for need in item.get("needs") or []:
            pb_id = need.get("playbook_id")
            pb_ver = playbook_versions_by_id.get(pb_id) if pb_id else None
            step_idx = int(need.get("step", 0))
            step_id = need.get("step_id")
            if step_id is None and pb_ver is not None:
                ver_steps = step_ids_by_version.get(int(pb_ver)) or []
                if 0 <= step_idx < len(ver_steps):
                    step_id = ver_steps[step_idx]
            fid = fault_ids.get(need["fault_key"]) if need.get("fault_key") else None
            need_row = await tx.insert(
                needs,
                {
                    "case_id": cid,
                    "summary": _scrub(services, need["summary"]) or "",
                    "situation_type": need["situation_type"],
                    "flags": need.get("flags") or [],
                    "playbook_id": pb_id,
                    "playbook_version_id": pb_ver,
                    "ruleset_seq": ruleset_seq if pb_id else 0,
                    "step": step_idx,
                    "step_id": step_id,
                    "lane": need.get("lane") or "constrained",
                    "hypothesis": _scrub(services, need.get("hypothesis")),
                    "changes_if": _scrub(services, need.get("changes_if")),
                    "waiting_on": need.get("waiting_on"),
                    "fault_id": fid,
                    "status": need.get("status", "open"),
                    "created_at": created_at,
                },
            )
            if first_need_id is None:
                first_need_id = int(need_row["id"])
            bump("needs")

        for promise in item.get("promises") or []:
            await tx.insert(
                promises,
                {
                    "case_id": cid,
                    "reservation_id": item.get("reservation_id"),
                    "to_whom": promise.get("to_whom", "guest"),
                    "text": _scrub(services, promise["text"]) or "",
                    "due_at": _ts(promise.get("due_at")),
                    "made_by": promise["made_by"],
                    "source_ref": promise.get("source_ref") or f"seed:{item['key']}",
                    "status": promise.get("status", "open"),
                    "created_at": created_at,
                },
            )
            bump("promises")

        assist = item.get("assist") or {}
        if assist.get("next_action"):
            await tx.insert(
                assist_items,
                {
                    "case_id": cid,
                    "kind": "next_action",
                    "body": {"what": _scrub(services, assist["next_action"])},
                    "source_refs": [],
                    "created_at": seeded_at,
                },
            )
            bump("assist_items")
        if assist.get("suggested_reply"):
            await tx.insert(
                assist_items,
                {
                    "case_id": cid,
                    "kind": "suggested_reply",
                    "body": {"text": _scrub(services, assist["suggested_reply"])},
                    "source_refs": [],
                    "created_at": seeded_at,
                },
            )
            bump("assist_items")
        for idx, warning in enumerate(assist.get("warnings") or [], start=1):
            await tx.insert(
                assist_items,
                {
                    "case_id": cid,
                    "kind": "warning",
                    "body": {
                        "key": f"seed:{item['key']}:warn:{idx}",
                        "text": _scrub(services, warning),
                    },
                    "source_refs": [],
                    "created_at": seeded_at,
                },
            )
            bump("assist_items")
        for idx, prop in enumerate(assist.get("proposed_actions") or [], start=1):
            await tx.insert(
                assist_items,
                {
                    "case_id": cid,
                    "kind": "proposed_action",
                    "body": {
                        "key": prop.get("key") or f"seed:{item['key']}:prop:{idx}",
                        "tool": prop["tool"],
                        "args": prop.get("args") or {},
                        "level": prop.get("level", "notify"),
                        "reason": _scrub(services, prop.get("reason")),
                    },
                    "source_refs": [],
                    "created_at": seeded_at,
                },
            )
            bump("assist_items")

        for task in item.get("tasks") or []:
            t_row = await tx.insert(
                tickets,
                {
                    "type": task.get("type", "handover"),
                    "case_id": cid,
                    "need_id": first_need_id,
                    "unit_id": item.get("unit_id"),
                    "reservation_id": item.get("reservation_id"),
                    "title": _scrub(services, task["title"]) or "",
                    "brief": {"body": _scrub(services, task["title"]) or ""},
                    "owner_type": task.get("owner_type", "team"),
                    "owner_ref": task["owner_ref"],
                    "accepted_by": task.get("accepted_by"),
                    "due_at": _ts(task.get("due_at")),
                    "goal_key": task.get("goal_key"),
                    "case_ids": [cid],
                    "rank_band": int(task.get("rank_band", c_band)),
                    "rank_score": int(task.get("rank_score", c_score)),
                    "rank_reasons": list(
                        task.get("rank_reasons") or [f"linked to band {c_band} case(s)"]
                    ),
                    "status": task.get("status", "open"),
                    "source": "seed",
                    "created_at": created_at,
                    "updated_at": seeded_at,
                },
            )
            await tx.insert(
                ticket_links,
                {"ticket_id": t_row["id"], "subject_type": "case", "subject_id": cid},
            )
            bump("tickets")

        timeline = item.get("timeline") or []
        if timeline:
            sess = await tx.insert(
                agent_sessions,
                {
                    "subject_type": "case",
                    "subject_id": cid,
                    "status": "active",
                    "last_seq": len(timeline),
                    "created_at": created_at,
                    "updated_at": seeded_at,
                },
            )
            bump("agent_sessions")
            for seq, entry in enumerate(timeline, start=1):
                await tx.insert(
                    session_messages,
                    {
                        "session_id": sess["id"],
                        "seq": seq,
                        "at": _ts(entry.get("at")) or seeded_at,
                        "role": entry["role"],
                        "raw": {"source": "seed"},
                        "text": _scrub(services, entry["text"]),
                    },
                )
                bump("session_messages")

    # 3. Fault impacts linked to cases.
    for fault_id, imp in deferred_impacts:
        await tx.insert(
            impacts,
            {
                "fault_id": fault_id,
                "reservation_id": imp["reservation_id"],
                "case_id": case_ids.get(imp["case_key"]) if imp.get("case_key") else None,
                "state": imp.get("state", "possible"),
                "created_at": seeded_at,
            },
        )
        bump("impacts")

    # 4. Owner approval decision tickets.
    for appr in data.get("owner_approvals") or []:
        cid = case_ids.get(appr["case_key"]) if appr.get("case_key") else None
        parent_band, parent_score, _ = case_ranks.get(cid, (3, 0, [])) if cid else (3, 0, [])
        t_row = await tx.insert(
            tickets,
            {
                "type": "decision",
                "case_id": cid,
                "unit_id": appr.get("unit_id"),
                "title": _scrub(services, appr["title"]) or "",
                "brief": {"body": _scrub(services, appr["summary"]) or ""},
                "owner_type": "property_manager",
                "owner_ref": appr["owner_ref"],
                "cost_estimate_eur": appr.get("amount_eur"),
                "budget_ceiling_eur": appr.get("consent_threshold_eur"),
                "decision": {
                    "vendor": appr.get("vendor"),
                    "amount_eur": appr.get("amount_eur"),
                    "quote_ref": appr.get("quote_ref"),
                    "why": _scrub(services, appr["summary"]),
                    "question": _scrub(services, appr["title"]),
                    "property_ids": [appr["property_id"]] if appr.get("property_id") else [],
                    "limits": {"consent_threshold_eur": appr.get("consent_threshold_eur", 0)},
                },
                "decide_by": _ts(appr.get("decide_by")),
                "case_ids": [cid] if cid else [],
                "rank_band": int(appr.get("rank_band", parent_band)),
                "rank_score": int(appr.get("rank_score", parent_score)),
                "rank_reasons": list(
                    appr.get("rank_reasons") or [f"linked to band {parent_band} case(s)"]
                ),
                "goal_key": appr.get("goal_key"),
                "status": appr.get("status", "open"),
                "source": "seed",
                "created_at": _ts(appr.get("created_at")) or seeded_at,
                "updated_at": seeded_at,
            },
        )
        if cid:
            await tx.insert(
                ticket_links,
                {"ticket_id": t_row["id"], "subject_type": "case", "subject_id": cid},
            )
        bump("owner_approvals")

    # 5. Owner portal conversations & messages.
    owner_convs: dict[str, int] = {}
    for msg in data.get("owner_messages") or []:
        owner_name = msg["owner_name"]
        conv_id = owner_convs.get(owner_name)
        if conv_id is None:
            conv = await tx.insert(
                conversations,
                {
                    "counterpart_type": "owner",
                    "counterpart_ref": owner_name,
                    "channel": "portal",
                    "pack_metadata": {"recipientName": owner_name},
                    "created_at": _ts(msg.get("at")) or seeded_at,
                },
            )
            conv_id = int(conv["id"])
            owner_convs[owner_name] = conv_id
            bump("owner_conversations")
        await tx.insert(
            messages,
            {
                "conversation_id": conv_id,
                "at": _ts(msg.get("at")) or seeded_at,
                "direction": msg.get("direction", "out"),
                "sender_type": msg.get("sender_type", "staff"),
                "sender_name": msg.get("sender_name"),
                "text": _scrub(services, msg["body"]) or "",
                "language": msg.get("language", "de"),
                "source": "seed",
                "delivery_status": "delivered",
                "idem_key": msg.get("idem_key"),
            },
        )
        bump("owner_messages")

    # 6. Historical precedents.
    for prec in data.get("precedents") or []:
        await tx.insert(
            precedents,
            {
                "situation_type": prec["situation_type"],
                "unit_id": prec.get("unit_id"),
                "fault_family": prec.get("fault_family"),
                "what_was_done": _scrub(services, prec["what_was_done"]) or "",
                "compensation": _scrub(services, prec.get("compensation")),
                "outcome": prec.get("outcome"),
                "decided_by_team": prec.get("decided_by_team"),
                "source_ref": prec.get("source_ref"),
                "at": _ts(prec.get("at")) or seeded_at,
            },
        )
        bump("precedents")

    # 7. Knowledge fix proposals.
    for fix in data.get("knowledge_fixes") or []:
        fact_id = None
        if fix.get("fact_subject") and fix.get("fact_attribute"):
            fact_id = fact_ids_by_key.get((fix["fact_subject"], fix["fact_attribute"]))
        await tx.insert(
            knowledge_fixes,
            {
                "source_ref": fix["source_ref"],
                "fact_id": fact_id,
                "owner_person": fix.get("owner_person"),
                "current_text": _scrub(services, fix["current_text"]) or "",
                "proposed_text": _scrub(services, fix["proposed_text"]) or "",
                "evidence": [_scrub(services, e) for e in fix.get("evidence") or []],
                "affected_stays": fix.get("affected_stays") or [],
                "status": fix.get("status", "pending"),
                "created_at": seeded_at,
            },
        )
        bump("knowledge_fixes")

    # 8. Property-level vendor preferences.
    for pref in data.get("vendor_preferences") or []:
        vid = vendor_ids_by_name.get(pref["vendor_name"])
        if vid is None:
            continue
        await tx.insert(
            vendor_preferences,
            {
                "scope_type": pref["scope_type"],
                "scope_id": pref["scope_id"],
                "trade": pref["trade"],
                "vendor_id": vid,
                "kind": pref.get("kind", "preferred"),
                "reason": _scrub(services, pref.get("reason")),
                "set_by": pref.get("set_by"),
            },
        )
        bump("vendor_preferences")

    # 9. Operational inventory items (upsert over pack defaults so seed.json is authoritative).
    from sqlalchemy.dialects.postgresql import insert as pg_insert

    from app.ingest.goal_keys import slugify
    from app.inventory.seed import aliases_for

    for inv in data.get("inventory_items") or []:
        name = inv["name"].strip()
        slug = inv.get("slug") or slugify(name).replace("-", "_")
        inv_type = inv["inventory_type"]
        total = int(inv.get("quantity_total", 1))
        avail = int(inv.get("quantity_available", total))
        aliases = list(
            dict.fromkeys(
                aliases_for(name, slug) + [str(a).strip().lower() for a in inv.get("aliases") or []]
            )
        )
        delivery_mode = inv.get("delivery_mode") or (
            "in_room" if inv_type == "in_room" else "staff_delivery"
        )
        req_approval = (
            bool(inv["requires_approval"])
            if inv.get("requires_approval") is not None
            else (inv_type == "extra")
        )
        row_values = {
            "organisation_id": tx.org,
            "scope_type": inv["scope_type"],
            "scope_id": inv["scope_id"],
            "inventory_type": inv_type,
            "name": name,
            "slug": slug,
            "aliases": aliases,
            "category": inv.get("category") or "reusable",
            "quantity_total": total,
            "quantity_available": avail,
            "status": inv.get("status") or "available",
            "location": _scrub(services, inv.get("location")),
            "instructions": _scrub(services, inv.get("instructions")),
            "delivery_mode": delivery_mode,
            "requires_approval": req_approval,
            "fee_eur": inv.get("fee_eur"),
            "notes": _scrub(services, inv.get("notes")),
            "source": "seed",
            "created_at": seeded_at,
            "updated_at": seeded_at,
        }
        stmt = (
            pg_insert(inventory_items)
            .values(row_values)
            .on_conflict_do_update(
                constraint="uq_inventory_items_scope_slug_type",
                set_={
                    k: row_values[k]
                    for k in (
                        "name",
                        "aliases",
                        "category",
                        "quantity_total",
                        "quantity_available",
                        "status",
                        "location",
                        "instructions",
                        "delivery_mode",
                        "requires_approval",
                        "fee_eur",
                        "notes",
                        "source",
                        "updated_at",
                    )
                },
            )
        )
        await tx.execute(stmt)
        bump("inventory_items")

    return counts


KEPT_ON_RESET = {"llm_cache"}


async def reset_database_identities(db: Database) -> tuple[int, list[str]]:
    """Empty the demo tables under the engine's maintenance lock."""
    async with db.activity(exclusive=True), db.tx() as tx:
        existing = set(
            await tx.scalars(
                sa.text("SELECT tablename FROM pg_tables WHERE schemaname = current_schema()")
            )
        )
        # Recorded model replies are keyed by their whole prompt, so they stay valid
        # across a reset and make a repeated run cheap; a pack reload keeps them too.
        tables = [table for table in metadata.sorted_tables if table.name not in KEPT_ON_RESET]
        targets = [table for table in tables if table.name in existing]
        missing = sorted(table.name for table in tables if table.name not in existing)
        if targets:
            preparer = tx.conn.dialect.identifier_preparer
            names = ", ".join(preparer.format_table(table) for table in targets)
            for attempt in range(40):
                try:
                    # A request can hold more than one table lock. Release partial locks
                    # before retrying so its transaction can finish in its own order.
                    async with tx.conn.begin_nested():
                        await tx.execute(
                            sa.text(f"LOCK TABLE {names} IN ACCESS EXCLUSIVE MODE NOWAIT")
                        )
                        await tx.execute(sa.text(f"TRUNCATE {names} RESTART IDENTITY"))
                    break
                except DBAPIError as exc:
                    if getattr(exc.orig, "sqlstate", None) != "55P03" or attempt == 39:
                        raise
                    await asyncio.sleep(0.05)
        return len(targets), missing


async def seed_database(
    services: Services,
    *,
    pack_path: Path | None = None,
    seed_file: Path = DEFAULT_SEED_FILE,
    pack_only: bool = False,
    sweep: bool = False,
    reset_identities: bool = False,
) -> dict[str, Any]:
    """Load the demo pack and operational seed data into PostgreSQL."""
    async with services.db.activity(exclusive=True):
        if reset_identities:
            await reset_database_identities(services.db)
        result = await load_pack(services, pack_path=pack_path)
        if not pack_only:
            async with services.db.tx() as tx:
                result["seed_counts"] = await seed_operational_data(
                    tx, services, seed_file=seed_file
                )
        if sweep:
            from app.replay.sim import startup_sweep

            result["startup_sweep"] = await startup_sweep(services)
        return result


async def _run_cli(args: argparse.Namespace) -> dict[str, Any]:
    settings = Settings()
    engine = create_async_engine(
        settings.async_database_url,
        pool_pre_ping=True,
        connect_args={"server_settings": {"timezone": "UTC"}},
    )
    try:
        async with httpx.AsyncClient() as client:
            services = build_services(settings, engine, client)
            try:
                return await seed_database(
                    services,
                    pack_path=Path(args.pack_path) if args.pack_path else None,
                    seed_file=Path(args.seed_file),
                    pack_only=args.pack_only,
                    sweep=args.sweep,
                    reset_identities=args.reset_identities,
                )
            finally:
                await services.db.close_activity()
    finally:
        await engine.dispose()


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="python -m app.db.seed",
        description="Load the Arbio demo pack and operational seed data into PostgreSQL.",
    )
    parser.add_argument(
        "--pack-path",
        default=None,
        help="Path to the pack directory (defaults to Settings.pack_path).",
    )
    parser.add_argument(
        "--seed-file",
        default=str(DEFAULT_SEED_FILE),
        help="Path to the operational seed JSON file (defaults to backend/data/seed.json).",
    )
    parser.add_argument(
        "--pack-only",
        action="store_true",
        help="Load only the static pack mirror, playbooks, vendors, and tasks.",
    )
    parser.add_argument(
        "--sweep",
        action="store_true",
        help="Run the scheduler startup sweep after seeding.",
    )
    parser.add_argument(
        "--reset-identities",
        action="store_true",
        help="Truncate all application tables and reset their IDs before seeding.",
    )
    args = parser.parse_args(argv)
    result = asyncio.run(_run_cli(args))
    print(f"Seeded snapshot_at={result['snapshot_at']}")
    print("Pack rows:")
    for key, val in sorted(result.get("counts", {}).items()):
        print(f"  {key}: {val}")
    if "seed_counts" in result:
        print("Operational seed rows:")
        for key, val in sorted(result["seed_counts"].items()):
            print(f"  {key}: {val}")


if __name__ == "__main__":
    main()
