"""Tests for operational seed data integrity and database seeding (`make seed`)."""

import json
import re
from pathlib import Path

import pytest
import sqlalchemy as sa

from app.api.ui.schema import BootstrapPayload
from app.db.models import (
    INVENTORY_CATEGORIES,
    INVENTORY_DELIVERY_MODES,
    INVENTORY_STATUSES,
    INVENTORY_TYPES,
    assist_items,
    cases,
    faults,
    impacts,
    inventory_items,
    knowledge_fixes,
    needs,
    precedents,
    promises,
    tickets,
    vendor_preferences,
)
from app.db.seed import DEFAULT_SEED_FILE, seed_database
from app.tools.names import ALL_TOOLS
from app.tools.registry import load_all

BACKEND = Path(__file__).resolve().parents[1]
PACK = BACKEND / "data" / "pack"
CONFIG = BACKEND / "config"
PLAYBOOKS = BACKEND / "app" / "playbooks" / "seed"
ISO_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:[+-]\d{2}:\d{2}|Z)$")


def _pack_known_secret_values() -> set[str]:
    locks = json.loads((PACK / "smart_locks.json").read_text())
    units = json.loads((PACK / "units.json").read_text())
    values = {c["code"] for c in locks["accessCodes"]}
    values |= {u["profile"]["wifiDetails"]["password"] for u in units}
    return values | {
        "1937",
        "2580",
        "8852",
        "3307",
        "4471",
        "8124",
        "25582",
        "95881",
        "50011",
        "Neukoelln2020",
    }


def test_seed_json_references_valid_pack_ids_and_has_no_raw_codes():
    seed = json.loads(DEFAULT_SEED_FILE.read_text())
    raw_text = DEFAULT_SEED_FILE.read_text()

    # Never leak raw credentials or door codes into seed.json.
    leaks = [
        val
        for val in _pack_known_secret_values()
        if re.search(r"(?<![\w])" + re.escape(val) + r"(?![\w])", raw_text)
    ]
    assert leaks == []

    props = {p["resourceId"] for p in json.loads((PACK / "properties.json").read_text())}
    units = {u["resourceId"] for u in json.loads((PACK / "units.json").read_text())}
    reservations = {r["resourceId"] for r in json.loads((PACK / "reservations.json").read_text())}
    people = {p["_id"]: p for p in json.loads((PACK / "people.json").read_text())}
    knowledge = {k["resourceId"] for k in json.loads((PACK / "knowledge.json").read_text())}
    vendors = {v["name"] for v in json.loads((CONFIG / "vendors.seed.json").read_text())["vendors"]}
    playbook_steps: dict[str, list[str]] = {}
    for p in PLAYBOOKS.glob("*.json"):
        if p.name == "rules.seed.json":
            continue
        body = json.loads(p.read_text())
        playbook_steps[p.stem] = [
            str(s.get("id") or f"step_{i}") for i, s in enumerate(body.get("steps") or [])
        ]
    playbooks = set(playbook_steps)
    registry = load_all()

    # Every ISO timestamp in seed.json must be UTC (ending in Z).
    def _check_utc(obj: object) -> None:
        if isinstance(obj, dict):
            for v in obj.values():
                _check_utc(v)
        elif isinstance(obj, list):
            for v in obj:
                _check_utc(v)
        elif isinstance(obj, str) and ISO_RE.match(obj):
            assert obj.endswith("Z"), f"Non-UTC timestamp in seed.json: {obj}"

    _check_utc(seed)

    valid_scopes = props | units
    valid_lanes = {"rule", "constrained", "open"}
    fault_keys = {f["key"] for f in seed["faults"]}
    case_keys = {c["key"] for c in seed["cases"]}

    assert len(fault_keys) == len(seed["faults"]) > 0
    assert len(case_keys) == len(seed["cases"]) > 0

    for fault in seed["faults"]:
        assert fault["scope_id"] in valid_scopes
        if fault.get("playbook_id"):
            assert fault["playbook_id"] in playbooks
        assert fault.get("lane") in valid_lanes
        assert 1 <= int(fault["rank_band"]) <= 5
        assert fault.get("rank_reasons")
        for imp in fault.get("impacts") or []:
            assert imp["reservation_id"] in reservations
            if imp.get("case_key"):
                assert imp["case_key"] in case_keys

    goal_keys: set[str] = set()
    for case in seed["cases"]:
        assert case["reservation_id"] in reservations
        assert case["unit_id"] in units
        assert 1 <= int(case["rank_band"]) <= 5
        assert case.get("rank_reasons")
        if case.get("behind_person"):
            assert case["behind_person"] in people
        for need in case.get("needs") or []:
            assert need.get("lane") in valid_lanes
            if need.get("playbook_id"):
                pb_id = need["playbook_id"]
                assert pb_id in playbooks
                steps = playbook_steps[pb_id]
                step_idx = int(need.get("step", 0))
                assert 0 <= step_idx < len(steps)
                assert need.get("step_id") == steps[step_idx]
            if need.get("fault_key"):
                assert need["fault_key"] in fault_keys
        for prop in (case.get("assist") or {}).get("proposed_actions") or []:
            assert prop["tool"] in ALL_TOOLS
            registry.validate(prop["tool"], prop.get("args") or {})
        for task in case.get("tasks") or []:
            if task.get("goal_key"):
                assert task["goal_key"] not in goal_keys
                goal_keys.add(task["goal_key"])

    for appr in seed["owner_approvals"]:
        assert appr["owner_ref"] in people and people[appr["owner_ref"]]["type"] == "Owner"
        assert appr["property_id"] in props
        assert appr["unit_id"] in units
        assert 1 <= int(appr["rank_band"]) <= 5
        assert appr.get("rank_reasons")
        if appr.get("case_key"):
            assert appr["case_key"] in case_keys
        if appr.get("goal_key"):
            assert appr["goal_key"] not in goal_keys
            goal_keys.add(appr["goal_key"])

    for fix in seed["knowledge_fixes"]:
        assert fix["source_ref"] in knowledge
        if fix.get("owner_person"):
            assert fix["owner_person"] in people
        for stay in fix.get("affected_stays") or []:
            assert stay in reservations

    for pref in seed["vendor_preferences"]:
        assert pref["scope_id"] in valid_scopes
        assert pref["vendor_name"] in vendors

    inv_keys: set[tuple[str, str, str, str]] = set()
    for inv in seed.get("inventory_items") or []:
        assert inv["scope_type"] in ("unit", "building", "property")
        assert inv["scope_id"] in valid_scopes
        assert inv["inventory_type"] in INVENTORY_TYPES
        assert inv.get("category", "reusable") in INVENTORY_CATEGORIES
        assert inv.get("status", "available") in INVENTORY_STATUSES
        assert inv.get("delivery_mode", "staff_delivery") in INVENTORY_DELIVERY_MODES
        total = int(inv.get("quantity_total", 1))
        avail = int(inv.get("quantity_available", total))
        assert 0 <= avail <= total
        key = (inv["scope_type"], inv["scope_id"], inv["slug"], inv["inventory_type"])
        assert key not in inv_keys
        inv_keys.add(key)


@pytest.mark.anyio
async def test_seed_database_is_idempotent_and_hydrates_bootstrap(app_client):
    client, services = app_client

    first = await seed_database(services)
    second = await seed_database(services)
    assert first["seed_counts"] == second["seed_counts"]

    async with services.db.tx() as tx:
        assert await tx.count(faults) == first["seed_counts"]["faults"]
        assert await tx.count(impacts) == first["seed_counts"]["impacts"]
        assert await tx.count(cases) == first["seed_counts"]["cases"]
        assert await tx.count(needs) == first["seed_counts"]["needs"]
        assert await tx.count(promises) == first["seed_counts"]["promises"]
        assert await tx.count(assist_items) == first["seed_counts"]["assist_items"]
        assert await tx.count(precedents) == first["seed_counts"]["precedents"]
        assert await tx.count(knowledge_fixes) == first["seed_counts"]["knowledge_fixes"]
        assert await tx.count(vendor_preferences) == first["seed_counts"]["vendor_preferences"]
        assert (
            await tx.count(inventory_items, inventory_items.c.source == "seed")
            == first["seed_counts"]["inventory_items"]
        )
        assert (
            await tx.count(tickets, tickets.c.type == "decision", tickets.c.source == "seed")
            == first["seed_counts"]["owner_approvals"]
        )

        # Ensure zero raw codes leaked into any non-vault column after seeding.
        values = _pack_known_secret_values()
        cols = await tx.all(
            sa.text(
                "select table_name, column_name from information_schema.columns where "
                "table_schema = 'public' and data_type in ('text', 'jsonb') and "
                "table_name not in ('credentials', 'alembic_version', 'llm_cache')"
            )
        )
        leaks = []
        for c in cols:
            col, table = c["column_name"], c["table_name"]
            rows = await tx.scalars(
                sa.text(f'select "{col}"::text from "{table}" where "{col}" is not null')
            )
            for text in rows:
                leaks += [
                    (table, col, v)
                    for v in values
                    if re.search(r"(?<![\w])" + re.escape(v) + r"(?![\w])", text)
                ]
        assert leaks == []

    response = await client.get("/api/v1/bootstrap")
    assert response.status_code == 200, response.text
    payload = BootstrapPayload.model_validate(response.json())
    assert len(payload.cases) == first["seed_counts"]["cases"]
    assert len(payload.owner_approvals) == first["seed_counts"]["owner_approvals"]
    assert len(payload.owner_messages) == first["seed_counts"]["owner_messages"]
    assert all(code.code.startswith("vault:") for code in payload.access_codes)
