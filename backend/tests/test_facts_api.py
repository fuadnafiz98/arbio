"""Facts, knowledge fixes, stay changes, payouts and metrics for admins (plan 12, 24.12)."""

import json
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy.dialects.postgresql import Range

from app.db.models import (
    agent_sessions,
    cases,
    credentials,
    events,
    facts,
    holds,
    knowledge,
    knowledge_chunks,
    knowledge_fixes,
    needs,
    reply_drafts,
    session_messages,
)
from app.identity.claims import Claims
from app.ingest import credentials as vault_store
from app.ingest.redact import make_handle
from app.stays.changes import move_reservation
from app.stays.payouts import pay_out
from app.tickets import decisions
from tests.conftest import ADMIN_GC, ADMIN_OPS, actor

pytestmark = pytest.mark.anyio
PACK = Path(__file__).resolve().parents[2] / "arbio-bbh-2026" / "data"

STUDIO_11 = "unt-04d1cfc2733a"
WORK_AND_STAY = "unt-467bd4d4d64f"
DANIEL = "rsv-198d6c3f0eda"
ROBERT = "rsv-e4c67947410e"
LOFT = "unt-01c572fed84c"


def known_values() -> set[str]:
    locks = json.loads((PACK / "smart_locks.json").read_text())
    units = json.loads((PACK / "units.json").read_text())
    return (
        {c["code"] for c in locks["accessCodes"]}
        | {u["profile"]["wifiDetails"]["password"] for u in units}
        | {"1937", "2580", "8852", "3307", "4471", "8124", "Neukoelln2020"}
    )


async def _fact(services, subject: str, attribute: str):
    async with services.db.tx() as tx:
        return await tx.first(
            tx.select(facts, facts.c.subject == subject, facts.c.attribute == attribute)
        )


async def test_facts_list_handles_only_with_dependent_stays(app_client):
    client, _ = app_client
    r = await client.get(
        "/api/v1/facts", params={"status": "conflicting", "limit": 200}, headers=ADMIN_GC
    )
    assert r.status_code == 200
    items = {(f["subject"], f["attribute"]): f for f in r.json()["items"]}
    key_box = items[(STUDIO_11, "backup_key_code")]
    assert key_box["value"] == make_handle(STUDIO_11, "backup_key")
    assert {s["source_ref"] for s in key_box["sources"]} == {
        "kne-c0ef2ad3446e",
        f"{STUDIO_11}:notes",
    }
    assert all(s["value"] is None and s["source_at"] for s in key_box["sources"])
    assert DANIEL in {s["reservation_id"] for s in key_box["dependent_stays"]}
    assert all(v not in r.text for v in known_values())
    scoped = await client.get(
        "/api/v1/facts", params={"scope_id": "prp-0efd576848a5", "limit": 500}, headers=ADMIN_GC
    )
    assert {f["subject"] for f in scoped.json()["items"]} <= {
        "prp-0efd576848a5",
        STUDIO_11,
        "unt-6afae923ccc8",
        "unt-f781c5368a2e",
        "unt-a80ad179fd0b",
    }
    r = await client.get("/api/v1/facts", headers=actor("guest", "g", reservation_ids=[DANIEL]))
    assert r.status_code == 403


async def test_resolve_credential_by_source_proposes_a_fix_and_wakes_cases(app_client):
    client, services = app_client
    fact = await _fact(services, STUDIO_11, "backup_key_code")
    async with services.db.tx() as tx:
        case = await tx.insert(
            cases, {"reservation_id": DANIEL, "sender_ref": DANIEL, "unit_id": STUDIO_11}
        )
        await tx.insert(
            needs, {"case_id": case["id"], "summary": "Cannot get in", "situation_type": "lockout"}
        )
    r = await client.post(
        f"/api/v1/facts/{fact['id']}/resolve",
        json={"confirmed_source_ref": f"{STUDIO_11}:notes"},
        headers=ADMIN_GC,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["fact"]["status"] == "confirmed"
    assert body["woken_case_ids"] == [case["id"]]
    assert all(v not in r.text for v in known_values())
    handle = make_handle(STUDIO_11, "backup_key")
    async with services.db.tx() as tx:
        rows = {
            c["source_ref"]: c["status"]
            for c in await tx.all(tx.select(credentials, credentials.c.handle == handle))
        }
        value = await vault_store.reveal(tx, services.vault, handle, services.now())
        fixes = await tx.all(tx.select(knowledge_fixes, knowledge_fixes.c.fact_id == fact["id"]))
        timer = await tx.all(tx.select(events, events.c.kind == "timer"))
    assert rows == {f"{STUDIO_11}:notes": "confirmed", "kne-c0ef2ad3446e": "superseded"}
    assert value == "2580"
    assert [f["source_ref"] for f in fixes] == ["kne-c0ef2ad3446e"]
    fix = fixes[0]
    assert handle in fix["proposed_text"] and "1937" not in fix["proposed_text"]
    assert "2580" not in fix["proposed_text"]
    assert fix["owner_person"] == "ee1603d1d91df0af67ac0065"
    assert DANIEL in {s["reservation_id"] for s in fix["affected_stays"]}
    assert any(e["refs"].get("case_id") == case["id"] for e in timer)
    listed = (
        await client.get("/api/v1/knowledge-fixes", params={"status": "pending"}, headers=ADMIN_GC)
    ).json()["items"]
    assert fix["id"] in {f["id"] for f in listed}


async def test_resolve_credential_with_a_new_value_never_echoes_it(app_client):
    client, services = app_client
    fact = await _fact(services, WORK_AND_STAY, "wifi_password")
    r = await client.post(
        f"/api/v1/facts/{fact['id']}/resolve",
        json={"new_value": "Kanal-New-2026"},
        headers=ADMIN_GC,
    )
    assert r.status_code == 200
    assert "Kanal-New-2026" not in r.text
    assert r.json()["fact"]["status"] == "confirmed"
    handle = make_handle(WORK_AND_STAY, "wifi")
    async with services.db.tx() as tx:
        assert await vault_store.reveal(tx, services.vault, handle, services.now()) == (
            "Kanal-New-2026"
        )
        fixes = await tx.all(tx.select(knowledge_fixes, knowledge_fixes.c.fact_id == fact["id"]))
    assert [f["source_ref"] for f in fixes] == ["kne-4ce8284acf81"]
    assert "Kanal-New-2026" not in fixes[0]["proposed_text"]


async def test_resolve_plain_fact_then_accept_and_reject_fixes(app_client):
    client, services = app_client
    ssid = await _fact(services, WORK_AND_STAY, "wifi_ssid")
    router = await _fact(services, WORK_AND_STAY, "router")
    assert ssid["status"] == "conflicting" and router["status"] == "conflicting"
    r = await client.post(
        f"/api/v1/facts/{ssid['id']}/resolve",
        json={"confirmed_source_ref": f"{WORK_AND_STAY}:record"},
        headers=ADMIN_GC,
    )
    assert r.status_code == 200
    assert r.json()["fact"]["value"] == "KB12-5G"
    fix_id = r.json()["knowledge_fix_ids"][0]
    async with services.db.tx() as tx:
        fix = await tx.get(knowledge_fixes, fix_id)
    assert "KB12-5G" in fix["proposed_text"] and "Kanalblick-12" not in fix["proposed_text"]
    assert "Kanalblick-12" in fix["current_text"]
    r = await client.post(
        f"/api/v1/knowledge-fixes/{fix_id}/decide", json={"decision": "accept"}, headers=ADMIN_GC
    )
    assert r.status_code == 200 and r.json()["status"] == "accepted"
    async with services.db.tx() as tx:
        k = await tx.get(knowledge, "kne-4ce8284acf81")
        chunks = await tx.all(
            tx.select(knowledge_chunks, knowledge_chunks.c.source_ref == "kne-4ce8284acf81")
        )
    assert "KB12-5G" in k["body"] and "Kanalblick-12" not in k["body"]
    assert chunks and all("Kanalblick-12" not in c["text"] for c in chunks)
    assert any("KB12-5G" in c["text"] for c in chunks)
    r = await client.post(
        f"/api/v1/knowledge-fixes/{fix_id}/decide", json={"decision": "accept"}, headers=ADMIN_GC
    )
    assert r.status_code == 409

    r = await client.post(
        f"/api/v1/facts/{router['id']}/resolve",
        json={"new_value": "FRITZ!Box 5590 Fiber"},
        headers=ADMIN_GC,
    )
    fix_id = r.json()["knowledge_fix_ids"][0]
    async with services.db.tx() as tx:
        fix = await tx.get(knowledge_fixes, fix_id)
    assert "Vodafone Station" not in fix["proposed_text"]
    r = await client.post(
        f"/api/v1/knowledge-fixes/{fix_id}/decide", json={"decision": "edit"}, headers=ADMIN_GC
    )
    assert r.status_code == 422
    r = await client.post(
        f"/api/v1/knowledge-fixes/{fix_id}/decide",
        json={"decision": "reject", "reason": "The owner will rewrite the page"},
        headers=ADMIN_GC,
    )
    assert r.status_code == 200 and r.json()["status"] == "rejected"


async def test_edit_keeps_codes_out_of_knowledge(app_client):
    client, services = app_client
    fact = await _fact(services, STUDIO_11, "backup_key_code")
    r = await client.post(
        f"/api/v1/facts/{fact['id']}/resolve",
        json={"confirmed_source_ref": f"{STUDIO_11}:notes"},
        headers=ADMIN_GC,
    )
    fix_id = r.json()["knowledge_fix_ids"][0]
    r = await client.post(
        f"/api/v1/knowledge-fixes/{fix_id}/decide",
        json={"decision": "edit", "text": "Backup key: keybox in the bike room, code 2580."},
        headers=ADMIN_GC,
    )
    assert r.status_code == 200 and r.json()["status"] == "edited"
    async with services.db.tx() as tx:
        k = await tx.get(knowledge, "kne-c0ef2ad3446e")
    assert "2580" not in k["body"] and "{{cred:" in k["body"]


async def test_stay_changes_and_payouts_with_their_decision(app_client):
    client, services = app_client
    ops = Claims(role="admin", sub="b98583a0916569eacd8924b7", team="central_ops", step_up=True)
    gx = Claims(role="admin", sub="326e4d325e96b1ed479694dd", team="guest_experience", step_up=True)
    async with services.db.tx() as tx:
        hold = await tx.insert(
            holds,
            {
                "unit_id": LOFT,
                "nights": Range(date(2026, 12, 3), date(2026, 12, 6), bounds="[)"),
                "for_reservation": ROBERT,
                "status": "active",
            },
        )
        d = await decisions.request(
            tx,
            services,
            kind="choice",
            title="Double booking",
            approver_type="team",
            approver_ref="central_ops",
            options=[{"id": "move", "label": "Move", "action": "move"}],
            reservation_id=ROBERT,
        )
        await decisions.decide(tx, services, d["id"], ops, {"option_id": "move"})
        c = await decisions.request(
            tx,
            services,
            kind="guest_consent",
            title="Move?",
            approver_type="guest",
            approver_ref=ROBERT,
            reservation_id=ROBERT,
        )
        await decisions.decide(
            tx,
            services,
            c["id"],
            Claims(role="guest", sub="g", reservation_ids=[ROBERT]),
            {"answer": "yes"},
        )
        await move_reservation(
            tx,
            services,
            reservation_id=ROBERT,
            to_unit_id=LOFT,
            hold_id=hold["id"],
            decision_ticket_id=d["id"],
            consent_ticket_id=c["id"],
            case_id=None,
        )
        m = await decisions.request(
            tx,
            services,
            kind="amount",
            title="Goodwill",
            approver_type="team",
            approver_ref="guest_experience",
            amount_eur=80,
            reservation_id=ROBERT,
        )
        await decisions.decide(tx, services, m["id"], gx, {"amount_eur": 80})
        await pay_out(
            tx,
            services,
            decision_ticket_id=m["id"],
            amount_eur=80,
            kind="compensation",
            reservation_id=ROBERT,
            case_id=None,
        )
    r = await client.get(
        "/api/v1/stay-changes", params={"reservation_id": ROBERT}, headers=ADMIN_OPS
    )
    assert r.status_code == 200
    [change] = r.json()["items"]
    assert (change["kind"], change["from_unit"], change["to_unit"]) == ("move", WORK_AND_STAY, LOFT)
    assert change["nights"] == {"from": "2026-12-03", "to": "2026-12-06"}
    assert change["decision_ticket"]["id"] == d["id"]
    assert change["decision_ticket"]["status"] == "decided"
    assert change["consent_ticket"]["result"]["answer"] == "yes"
    r = await client.get("/api/v1/payouts", params={"reservation_id": ROBERT}, headers=ADMIN_OPS)
    [p] = r.json()["items"]
    assert p["amount_eur"] == 80 and p["status"] == "sent"
    assert p["decision_ticket"]["id"] == m["id"]
    r = await client.get("/api/v1/payouts", params={"reservation_id": DANIEL}, headers=ADMIN_OPS)
    assert r.json()["items"] == []


async def test_metrics_fall_back_to_postgres(app_client):
    client, services = app_client
    now = services.now()
    async with services.db.tx() as tx:
        case = await tx.insert(
            cases,
            {
                "reservation_id": DANIEL,
                "sender_ref": DANIEL,
                "unit_id": STUDIO_11,
                "created_at": now,
            },
        )
        session = await tx.insert(
            agent_sessions, {"subject_type": "case", "subject_id": case["id"]}
        )
        await tx.insert_many(
            session_messages,
            [
                {
                    "session_id": session["id"],
                    "seq": 1,
                    "at": now,
                    "role": "model",
                    "tier": 1,
                    "tokens_in": 1000,
                    "tokens_out": 500,
                },
                {
                    "session_id": session["id"],
                    "seq": 2,
                    "at": now,
                    "role": "model",
                    "tier": 2,
                    "tokens_in": 3000,
                    "tokens_out": 500,
                },
            ],
        )
        await tx.insert(
            reply_drafts,
            {
                "case_id": case["id"],
                "audience": "guest",
                "brief": {},
                "draft": "Hi",
                "final": "Hello",
                "edited": True,
                "status": "sent",
                "at": now,
                "sent_at": now,
            },
        )
    r = await client.get("/api/v1/metrics/summary", headers=ADMIN_GC)
    assert r.status_code == 200
    body = r.json()
    assert body["source"] == "postgres"
    for key in (
        "cost_per_case",
        "tier_mix",
        "first_answer",
        "closed_without_staff",
        "replies_edited_by_staff",
        "findings_per_task",
    ):
        assert key in body
    assert body["cost_per_case"]["eur_per_million_tokens"] > 0
    assert body["cost_per_case"]["tokens_total"] == 5000
    assert body["cost_per_case"]["cases"] == 1
    assert {t["tier"]: t["calls"] for t in body["tier_mix"]} == {1: 1, 2: 1}
    assert body["replies_edited_by_staff"] == {"sent": 1, "edited": 1, "share": 1.0}
    assert {t["name"] for t in body["findings_per_task"]} >= {"lock_health", "booking_overlap"}
