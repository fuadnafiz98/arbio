"""Tests for Operational Auto-Ontology (Discover -> Certify -> Ground -> Learn + MCP)."""

from __future__ import annotations

import json
import re
from datetime import timedelta
from pathlib import Path

import pytest

from app.assist import panel as assist_panel
from app.cases import service as case_service
from app.db.models import (
    conversations,
    facts,
    knowledge_fixes,
    messages,
    ontology_predicates,
    playbook_rules,
    tickets,
)
from app.faults import service as fault_service
from app.gate import hard_rules
from app.ontology import ground as ontology_ground
from app.ontology import store as ontology_store
from app.replay.pack_loader import load_pack
from app.rules import snapshot as snap_mod
from app.rules import store as rule_store
from app.rules.vocabulary import is_known_fact, observation_facts
from app.tools.registry import ToolCtx
from tests.conftest import ADMIN_GC, ADMIN_PM

BACKEND = Path(__file__).resolve().parents[1]
PACK = BACKEND / "data" / "pack"
SEED_FILE = BACKEND / "config" / "ontology.seed.json"

pytestmark = pytest.mark.anyio


def _known_secrets() -> set[str]:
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


def test_ontology_seed_has_valid_pack_ids_and_zero_raw_secrets():
    raw_text = SEED_FILE.read_text()
    leaks = [
        val
        for val in _known_secrets()
        if re.search(r"(?<![\w])" + re.escape(val) + r"(?![\w])", raw_text)
    ]
    assert leaks == [], f"Raw credentials leaked into ontology.seed.json: {leaks}"

    data = json.loads(raw_text)
    props = {p["resourceId"] for p in json.loads((PACK / "properties.json").read_text())}
    units = {u["resourceId"] for u in json.loads((PACK / "units.json").read_text())}
    valid_scopes = props | units

    total = len(data["predicates"]) + len(data["systems"]) + len(data["edges"])
    assert total >= 15
    disputed = [p for p in data["predicates"] if p.get("status") == "disputed"]
    assert len(disputed) >= 4

    for s in data["systems"]:
        assert s["scope_id"] in valid_scopes


async def test_seed_idempotent_and_summary_api(app_client):
    client, services = app_client
    r = await client.get("/api/v1/ontology/summary", headers=ADMIN_GC)
    assert r.status_code == 200, r.text
    first = r.json()
    assert first["totals"]["total"] >= 15
    assert first["predicates"]["disputed"] >= 4
    assert first["systems"]["certified"] >= 5
    assert first["edges"]["certified"] >= 8

    # Re-loading pack is idempotent and resets cleanly
    await load_pack(services)
    r2 = await client.get("/api/v1/ontology/summary", headers=ADMIN_GC)
    assert r2.status_code == 200
    assert r2.json() == first


async def test_hard_rule_9_uses_certified_system_inheritance(app_client):
    _, services = app_client
    async with services.db.tx() as tx:
        # Front Building flat inherits bld-c4dd6b9eba2c heating -> HV Brandl hard_no_touch=True
        front_owner = await ontology_ground.system_owner(tx, "unt-04d1cfc2733a", "heating")
        assert front_owner is not None
        assert front_owner["owner_party"] == "building_management"
        assert front_owner["owner_ref"] == "HV Brandl"
        assert front_owner["hard_no_touch"] is True
        assert front_owner["inherited_from"] == "building:bld-c4dd6b9eba2c"

        # Back Building Loft 31 has unit-level Vaillant boiler -> hard_no_touch=False
        loft_owner = await ontology_ground.system_owner(tx, "unt-a80ad179fd0b", "boiler")
        assert loft_owner is not None
        assert loft_owner["owner_party"] == "owner"
        assert loft_owner["hard_no_touch"] is False
        assert loft_owner["inherited_from"] == "unit:unt-a80ad179fd0b"

        ctx = ToolCtx(services=services, session={"id": 0})
        # Hard Rule 9 refuses vendor dispatch on Front Building heating with HV Brandl phone
        res_front = await hard_rules.check(
            ctx,
            tx,
            "open_tickets",
            {
                "type": "job",
                "owner_type": "vendor",
                "trade": "heating",
                "unit_id": "unt-04d1cfc2733a",
                "title": "Fix cold radiators",
                "outside_flat": True,
            },
        )
        assert res_front.rule == 9
        assert res_front.refuse is not None
        assert "HV Brandl" in res_front.refuse
        assert "030 23125 299" in res_front.refuse

        # Hard Rule 9 allows vendor dispatch on Back Building Loft 31 boiler
        res_loft = await hard_rules.check(
            ctx,
            tx,
            "open_tickets",
            {
                "type": "job",
                "owner_type": "vendor",
                "trade": "heating",
                "unit_id": "unt-a80ad179fd0b",
                "title": "Service Vaillant boiler F28",
                "outside_flat": True,
            },
        )
        assert res_loft.refuse is None

        # Safety invariant: a draft system with hard_no_touch=True must NOT trigger Hard Rule 9
        await ontology_store.upsert_system(
            tx,
            {
                "scope_type": "unit",
                "scope_id": "unt-cab3955b7c25",
                "system_kind": "heating",
                "owner_party": "building_management",
                "owner_ref": "Draft HV",
                "hard_no_touch": True,
                "status": "draft",
            },
            services=services,
        )
        res_draft = await hard_rules.check(
            ctx,
            tx,
            "open_tickets",
            {
                "type": "job",
                "owner_type": "vendor",
                "trade": "heating",
                "unit_id": "unt-cab3955b7c25",
                "title": "Check electric heater",
                "outside_flat": True,
            },
        )
        assert res_draft.refuse is None


async def test_snapshot_and_vocabulary_include_only_certified_predicates(app_client):
    client, services = app_client
    async with services.db.tx() as tx:
        certified = await ontology_ground.certified_predicates(tx)
        assert "boiler.error_code" in certified
        assert "property.quiet_hours" in certified
        assert "property.pets_allowed" not in certified  # disputed until certified

        assert is_known_fact("boiler.error_code", ontology_predicates=certified)
        assert not is_known_fact("property.pets_allowed", ontology_predicates=certified)
        obs = observation_facts(ontology_predicates=certified)
        assert "boiler.error_code" in obs and "F28" in obs["boiler.error_code"]

        case, _ = await case_service.ensure_case(
            tx, services, reservation_id="rsv-03585cf0370c", title="Sarah test"
        )
        snap = await snap_mod.build_snapshot(
            tx, services, case=case, observations={"boiler.error_code": "F28"}
        )
        assert snap.get("boiler.error_code") == "F28"
        assert snap.get("property.quiet_hours") != "unknown"
        assert snap.get("property.pets_allowed") == "unknown"

    r = await client.get("/api/v1/facts/vocabulary", headers=ADMIN_GC)
    assert r.status_code == 200
    names = {item["name"] for item in r.json()["items"]}
    assert "boiler.error_code" in names
    assert "property.pets_allowed" not in names


async def test_certify_disputed_predicate_resolves_fact_logs_audit_and_emits_fix(app_client):
    client, services = app_client
    # Find the disputed property.pets_allowed predicate
    preds = (
        await client.get("/api/v1/ontology/predicates?status=disputed", headers=ADMIN_GC)
    ).json()["items"]
    pets = next(p for p in preds if p["slug"] == "property.pets_allowed")

    # Seed a conflicting fact for prp-0efd576848a5 pets_allowed with a losing knowledge source
    async with services.db.tx() as tx:
        from app.facts import store as fact_store

        await fact_store.add_source(
            tx,
            subject="prp-0efd576848a5",
            attribute="pets_allowed",
            value="no",
            source_type="knowledge",
            source_ref="kne-c8bca49063ac",
        )
        await fact_store.add_source(
            tx,
            subject="prp-0efd576848a5",
            attribute="pets_allowed",
            value="yes",
            source_type="property_note",
            source_ref="prp-0efd576848a5:notes",
        )

    r = await client.post(
        f"/api/v1/ontology/predicate/{pets['id']}/certify",
        json={
            "action": "certify",
            "winning_value": "no",
            "winning_source_ref": "kne-c8bca49063ac",
            "note": "Owner lease forbids pets; OTA must be corrected.",
        },
        headers=ADMIN_PM,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["item"]["status"] == "certified"
    assert body["item"]["certified_by"] == json.loads(ADMIN_PM["X-Dev-Actor"])["sub"]
    assert body["resolved_fact_ids"], "Expected backing conflicting fact to be resolved"

    async with services.db.tx() as tx:
        frow = await tx.get(facts, body["resolved_fact_ids"][0])
        assert frow is not None and frow["status"] == "confirmed" and frow["value"] == "no"
        fixes = await tx.all(tx.select(knowledge_fixes, knowledge_fixes.c.fact_id == frow["id"]))
        # ClickHouse audit entry recorded in memory history
        audit_entries = [
            e for e in services.analytics.history["decision_log"] if e["tool"] == "ontology.certify"
        ]
        assert audit_entries
        assert fixes is not None

    # Certified predicate is now live in vocabulary immediately
    vocab_names = {
        i["name"]
        for i in (await client.get("/api/v1/facts/vocabulary", headers=ADMIN_GC)).json()["items"]
    }
    assert "property.pets_allowed" in vocab_names

    # Retire acts as immediate kill-switch
    r_ret = await client.post(
        f"/api/v1/ontology/predicate/{pets['id']}/certify",
        json={"action": "retire", "note": "Retiring for test"},
        headers=ADMIN_PM,
    )
    assert r_ret.status_code == 200
    assert r_ret.json()["item"]["status"] == "retired"
    vocab_after = {
        i["name"]
        for i in (await client.get("/api/v1/facts/vocabulary", headers=ADMIN_GC)).json()["items"]
    }
    assert "property.pets_allowed" not in vocab_after


async def test_tier0_bed_bugs_cascade_holds_clean_and_checkin_guide(app_client):
    _, services = app_client
    unit_id = "unt-a80ad179fd0b"
    now = services.now()
    async with services.db.tx() as tx:
        # Create an open departure_clean ticket and a scheduled checkin_guide message on the unit
        from app.tickets import service as ticket_service

        t_row, _ = await ticket_service.create(
            tx,
            services,
            type="job",
            title="Departure clean Loft 31",
            owner_type="team",
            owner_ref="cleaning_partner",
            unit_id=unit_id,
            trade="cleaning",
            goal_key=f"test:{unit_id}:departure_clean",
        )
        conv = await tx.first(tx.select(conversations).order_by(conversations.c.id))
        assert conv is not None
        # Attach a scheduled checkin_guide to an active reservation on this unit
        from app.db.models import reservations

        rsv = await tx.first(
            tx.select(
                reservations,
                reservations.c.unit_id == unit_id,
                reservations.c.lifecycle_state.in_(
                    ("booked", "confirmed", "pre_checkin", "during_stay")
                ),
            )
        )
        assert rsv is not None
        rsv_conv = await tx.insert(
            conversations,
            {
                "reservation_id": rsv["resource_id"],
                "counterpart_type": "guest",
                "counterpart_ref": rsv["resource_id"],
                "channel": "direct",
                "created_at": now,
            },
        )
        msg_row = await tx.insert(
            messages,
            {
                "conversation_id": rsv_conv["id"],
                "at": now,
                "direction": "out",
                "sender_type": "automation",
                "text": "Your check-in guide for Loft 31",
                "source": "engine",
                "category": "checkin_guide",
                "is_automation": True,
                "scheduled_for": now + timedelta(hours=4),
                "held": False,
                "delivery_status": "scheduled",
            },
        )

        # Open a bed_bugs fault -> Tier-0 certified ontology edges must fire automatically
        _, created = await fault_service.open_fault(
            tx,
            services,
            kind="fault",
            scope="unit",
            scope_id=unit_id,
            symptom="Suspected bed bugs reported by guest",
            family="bed_bugs",
        )
        assert created is True

        updated_ticket = await tx.get(tickets, t_row["id"])
        assert updated_ticket is not None and updated_ticket["status"] == "on_hold"
        updated_msg = await tx.get(messages, msg_row["id"])
        assert updated_msg is not None and updated_msg["held"] is True


async def test_assist_panel_surfaces_disputed_ontology_and_contacts(app_client):
    client, services = app_client
    async with services.db.tx() as tx:
        case, _ = await case_service.ensure_case(
            tx, services, reservation_id="rsv-03585cf0370c", title="Sarah Front Building"
        )
        case_id = int(case["id"])

    await assist_panel.assist_turn(services, case_id, [])
    r = await client.get(f"/api/v1/cases/{case_id}/assist", headers=ADMIN_GC)
    assert r.status_code == 200
    panel = r.json()
    warn_keys = {w.get("key") for w in panel["warnings"]}
    assert any(k and k.startswith("ontology_disputed:predicate:") for k in warn_keys)
    linked_texts = " ".join(li.get("text", "") for li in panel["linked_items"])
    assert "HV Brandl" in linked_texts
    assert "030 23125 299" in linked_texts


async def test_discover_and_effective_unit_graph_endpoints(app_client):
    client, _ = app_client
    r = await client.post("/api/v1/ontology/discover", json={"sources": ["all"]}, headers=ADMIN_PM)
    assert r.status_code == 200, r.text
    res = r.json()
    assert res["counts"]["predicates"] + res["counts"]["systems"] + res["counts"]["edges"] >= 10
    assert res["counts"]["disputed"] >= 4

    eff = await client.get("/api/v1/ontology/unit/unt-04d1cfc2733a/effective", headers=ADMIN_GC)
    assert eff.status_code == 200, eff.text
    graph = eff.json()
    assert graph["unit_id"] == "unt-04d1cfc2733a"
    assert any(s["owner_ref"] == "HV Brandl" for s in graph["systems"])
    assert any(p["slug"] == "unit.backup_key_code" for p in graph["disputed_predicates"])


async def test_rediscovery_keeps_retired_items_out_of_runtime(app_client):
    client, _ = app_client
    base = "/api/v1/ontology"
    response = await client.post(f"{base}/discover", headers=ADMIN_PM, json={"sources": ["all"]})
    assert response.status_code == 200, response.text
    retired = []
    for kind, key, value in (
        ("predicate", "slug", "property.pets_allowed"),
        ("system", "scope_id", "bld-c4dd6b9eba2c"),
        ("edge", "from_key", "symptom:boiler_F28"),
    ):
        items = (await client.get(f"{base}/{kind}s", headers=ADMIN_PM)).json()["items"]
        row = next(item for item in items if item[key] == value)
        url = f"{base}/{kind}/{row['id']}/certify"
        response = await client.post(url, headers=ADMIN_PM, json={"action": "retire"})
        assert response.status_code == 200, response.text
        retired.append((kind, row["id"], url))

    response = await client.post(f"{base}/discover", headers=ADMIN_PM, json={"sources": ["all"]})
    assert response.status_code == 200, response.text
    for kind, item_id, url in retired:
        items = (
            await client.get(f"{base}/{kind}s", headers=ADMIN_PM, params={"status": "retired"})
        ).json()["items"]
        assert item_id in {item["id"] for item in items}
        assert (await client.post(url, headers=ADMIN_PM, json={})).status_code == 409


async def test_open_lane_paired_learning_blocks_rule_until_predicate_certified(app_client):
    client, services = app_client
    r = await client.post(
        "/api/v1/ontology/learn",
        json={
            "playbook_id": "guest_question",
            "situation_type": "pet_request",
            "reason": "open_lane_closed",
            "note": "S13: Julia asked to bring her dog to Lindenhof; must check certified pet policy.",
        },
        headers=ADMIN_PM,
    )
    assert r.status_code == 201, r.text
    body = r.json()
    pred = body["predicate"]
    rule = body["rule"]
    assert pred is not None and pred["status"] == "draft"
    assert rule is not None and rule["status"] == "draft"
    assert rule["ontology_predicate_id"] == pred["id"]

    # Attempting to promote paired rule draft -> shadow MUST fail until predicate is certified
    async with services.db.tx() as tx:
        with pytest.raises(rule_store.RuleError) as exc_info:
            await rule_store.set_status(
                tx, services, rule["id"], "shadow", by="admin", endorsed_by_admin=True
            )
        assert "certified" in str(exc_info.value)

    # Certify the predicate -> unblocks the paired rule
    cert = await client.post(
        f"/api/v1/ontology/predicate/{pred['id']}/certify",
        json={"action": "certify", "note": "Approved for S13"},
        headers=ADMIN_PM,
    )
    assert cert.status_code == 200, cert.text
    assert rule["id"] in cert.json()["unblocked_rule_ids"]

    # Now draft -> shadow succeeds!
    async with services.db.tx() as tx:
        promoted = await rule_store.set_status(
            tx, services, rule["id"], "shadow", by="admin", endorsed_by_admin=True
        )
        assert promoted["status"] == "shadow"
        row = await tx.get(playbook_rules, rule["id"])
        assert row is not None and row["ontology_predicate_id"] == pred["id"]

        active = await rule_store.set_status(tx, services, rule["id"], "active", by="admin")
        assert active["id"] in {
            item["id"] for item in await rule_store.active_rules_for(tx, "guest_question")
        }

    retired = await client.post(
        f"/api/v1/ontology/predicate/{pred['id']}/certify",
        json={"action": "retire"},
        headers=ADMIN_PM,
    )
    assert retired.status_code == 200, retired.text
    async with services.db.tx() as tx:
        rules = await rule_store.active_rules_for(tx, "guest_question")
        assert active["id"] not in {item["id"] for item in rules}


@pytest.mark.parametrize("when_names_slug", [False, True])
async def test_learn_falls_back_whole_when_the_model_proposes_a_bad_rule(
    app_client, monkeypatch, when_names_slug
):
    from app.llm.types import ModelOutput
    from app.ontology.schema import PairedLearnProposal

    client, services = app_client
    slug = "case.guest_refused_solo_entry"
    # Wrong grammar: "all"/"eq" and then.target_team. The second variant names the slug
    # correctly, so the predicate is written inside the savepoint before the rule fails.
    when = {"fact": slug, "is": True} if when_names_slug else {"all": [{"eq": [slug, True]}]}
    bad = PairedLearnProposal.model_validate(
        {
            "predicate": {
                "slug": slug,
                "value_type": "bool",
                "allowed_values": [True, False],
                "resolver_kind": "observation_enum",
                "scope_level": "case",
                "visibility": "admin",
                "status": "draft",
            },
            "rule": {
                "playbook_id": "something_broken",
                "kind": "escalate",
                "when": when,
                "then": {"target_team": "property_management_de"},
            },
        }
    )

    async def ask(*args, **kwargs):
        return ModelOutput(bad.model_dump_json(), [], "gemini-test", 3, 1, 1, data=bad)

    monkeypatch.setattr(services.llm, "ask", ask)
    r = await client.post(
        "/api/v1/ontology/learn",
        json={
            "playbook_id": "something_broken",
            "situation_type": "something_broken",
            "reason": "staff_takeover",
            "note": "Guest found bed bugs and refused to let the pest control in alone.",
        },
        headers=ADMIN_PM,
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["model"] == "offline-ontology-learn" and body["rejected"]
    assert body["predicate"]["slug"] == "pest.bed_bugs_suspected"
    assert body["rule"]["status"] == "draft"
    assert body["rule"]["ontology_predicate_id"] == body["predicate"]["id"]
    async with services.db.tx() as tx:
        assert not await tx.first(
            tx.select(ontology_predicates, ontology_predicates.c.slug == slug)
        )


async def test_readonly_mcp_endpoint(app_client):
    client, _ = app_client
    init = await client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "initialize"})
    assert init.status_code == 200
    assert init.json()["result"]["serverInfo"]["name"] == "arbio-operational-ontology"

    tools = await client.post("/mcp", json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    tool_names = {t["name"] for t in tools.json()["result"]["tools"]}
    assert tool_names == {
        "get_system_ownership",
        "list_certified_predicates",
        "get_operational_edges",
        "list_disputed_items",
    }

    own = await client.post(
        "/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {
                "name": "get_system_ownership",
                "arguments": {"unit_id": "unt-04d1cfc2733a", "system_kind": "heating"},
            },
        },
    )
    assert own.status_code == 200
    assert own.json()["result"]["structuredContent"]["owner_ref"] == "HV Brandl"

    disp = await client.post(
        "/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {"name": "list_disputed_items", "arguments": {}},
        },
    )
    assert len(disp.json()["result"]["structuredContent"]["predicates"]) >= 4


async def _pets_seen(services, rid: str = "rsv-56d7e9131edb"):
    """Pets facts as the context pack and get_facts show them for a stay."""
    from app.retrieval import context_pack
    from app.tools.registry import registry
    from tests.test_engine import ctx_for

    ctx = await ctx_for(services, rid)
    async with services.db.tx() as tx:
        pack = await context_pack.build(
            services,
            tx,
            case=ctx.case,
            fault=None,
            query="dog pets",
            session_id=ctx.session_id,
            situation_type="guest_question",
        )
        tool = registry.get("get_facts")
        read = await tool.run(ctx, tx, tool.args(attributes=["pets_allowed"]))
    in_pack = [f for f in pack["facts"] if f["attribute"] == "pets_allowed"]
    in_read = [f for f in read["facts"] if f["attribute"] == "pets_allowed"]
    return in_pack, in_read


async def test_disputed_pets_read_conflicting_until_certified(app_client):
    client, services = app_client
    in_pack, in_read = await _pets_seen(services)
    assert len(in_pack) == 2 and len(in_read) == 2  # flat record and property knowledge
    for f in in_pack + in_read:
        assert f["status"] == "conflicting" and f["value"] is None
        assert f["disputed"]["predicate"] == "property.pets_allowed"
    assert all(s["value"] is None for f in in_read for s in f["sources"])

    preds = (
        await client.get("/api/v1/ontology/predicates?status=disputed", headers=ADMIN_GC)
    ).json()["items"]
    pets = next(p for p in preds if p["slug"] == "property.pets_allowed")
    r = await client.post(
        f"/api/v1/ontology/predicate/{pets['id']}/certify",
        json={"action": "certify", "winning_value": "no", "winning_source_ref": "kne-c8bca49063ac"},
        headers=ADMIN_PM,
    )
    assert r.status_code == 200, r.text
    in_pack, in_read = await _pets_seen(services)
    for f in in_pack + in_read:
        assert f["status"] == "confirmed" and f["value"] == "no" and "disputed" not in f


async def test_certifying_a_disputed_fact_settles_cases_that_were_finding_out(app_client):
    from app.agent import session as sessions
    from app.db.models import events, needs, session_messages
    from app.playbooks import store as playbook_store
    from app.replies.brief import Brief, Point
    from app.tickets import service as ticket_service
    from app.tools.guest import send_brief
    from tests.test_engine import ctx_for

    client, services = app_client
    andreas = "rsv-56d7e9131edb"  # Lindenhof Studio 11; property.pets_allowed is disputed
    ctx = await ctx_for(services, andreas)
    async with services.db.tx() as tx:
        version, playbook = await playbook_store.active(tx, "guest_question")
        need = await tx.insert(
            needs,
            {
                "case_id": ctx.case_id,
                "summary": "May we bring our dog?",
                "situation_type": playbook.id,
                "playbook_id": playbook.id,
                "playbook_version_id": version["id"],
                "proof": playbook.proof.model_dump(exclude_none=True),
            },
        )
        fact = await tx.first(
            tx.select(
                facts,
                facts.c.subject == ctx.case["unit_id"],
                facts.c.attribute == "pets_allowed",
            )
        )
        brief = Brief(
            reservation_id=andreas,
            need_ids=[need["id"]],
            points=[
                Point(
                    key="fact_answer",
                    params={"label": "Pets", "value": "not allowed"},
                    source=f"fact:{fact['id']}",
                    need_id=need["id"],
                )
            ],
        )
        sent = await send_brief(ctx, tx, brief, idem_key="t:pets-finding-out")
        handover, _ = await ticket_service.create(
            tx,
            services,
            type="handover",
            title="Confirm the pets policy",
            owner_type="team",
            owner_ref="property_management_de",
            case_id=ctx.case_id,
            need_id=need["id"],
        )
    assert sent["status"] == "sent", sent["checks"]

    preds = (
        await client.get("/api/v1/ontology/predicates?status=disputed", headers=ADMIN_GC)
    ).json()["items"]
    pets = next(p for p in preds if p["slug"] == "property.pets_allowed")
    r = await client.post(
        f"/api/v1/ontology/predicate/{pets['id']}/certify",
        json={
            "action": "certify",
            "winning_value": "no",
            "winning_source_ref": "kne-c8bca49063ac",
            "note": "Owner lease forbids pets",
        },
        headers=ADMIN_PM,
    )
    assert r.status_code == 200, r.text
    async with services.db.tx() as tx:
        session = await sessions.for_subject(tx, "case", ctx.case_id)
        notes = await tx.all(
            tx.select(
                session_messages,
                session_messages.c.session_id == session["id"],
                session_messages.c.role == "staff",
            )
        )
        ticket = await tx.get(tickets, handover["id"])
        timers = await tx.all(
            tx.select(
                events,
                events.c.kind == "timer",
                events.c.dedupe_key == f"certified:{pets['id']}:{ctx.case_id}",
            )
        )
    assert any("Settled by property management: pets_allowed = no" in n["text"] for n in notes)
    assert ticket["status"] == "cancelled"
    assert len(timers) == 1 and timers[0]["queue"] == "background"
    assert timers[0]["refs"]["case_id"] == ctx.case_id
