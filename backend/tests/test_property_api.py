"""Property manager dashboard: scope, privacy and consent in writing (plan sections 24.5, 28)."""

import re

import pytest
import sqlalchemy as sa

from app.db.models import reservations, ticket_updates, tickets, units
from app.faults.service import open_fault
from app.tickets import decisions
from app.tickets.service import add_update, create
from tests.conftest import actor

pytestmark = pytest.mark.anyio

LINDENHOF = "prp-0efd576848a5"
KANALBLICK = "prp-2907a8a99479"
LOFT_31 = "unt-a80ad179fd0b"
STUDIO_11 = "unt-04d1cfc2733a"
KANALBLICK_LOFT = "unt-01c572fed84c"
PM_LINDENHOF = actor("property_manager", "7744564f62565b04b93a2314", property_ids=[LINDENHOF])
PM_LINDENHOF_STEP_UP = actor(
    "property_manager", "7744564f62565b04b93a2314", property_ids=[LINDENHOF], step_up=True
)
PM_KANALBLICK = actor("property_manager", "2fcb089de60880a30459fbe0", property_ids=[KANALBLICK])


async def _lindenhof_guest_terms(services) -> set[str]:
    async with services.db.tx() as tx:
        unit_ids = await tx.scalars(
            tx.select_cols(units, units.c.resource_id).where(units.c.property_id == LINDENHOF)
        )
        rows = await tx.all(tx.select(reservations, reservations.c.unit_id.in_(list(unit_ids))))
    terms = set()
    for r in rows:
        for key in ("guest_first_name", "guest_last_name", "guest_name", "guest_email"):
            if r[key]:
                terms.add(r[key])
        if r["guest_phone"]:
            terms.add(r["guest_phone"])
    return terms


async def _seed_issues(services) -> dict[str, int]:
    """A boiler fault on Loft 31 (third time) and a fault on the Kanalblick Loft."""
    async with services.db.tx() as tx:
        boiler, _ = await open_fault(
            tx,
            services,
            kind="fault",
            scope="unit",
            scope_id=LOFT_31,
            symptom="No heating, boiler shows F.28 again. Reported by Jessica Garcia.",
            title="Boiler F.28 again",
            family="boiler",
            owner_team="property_management_de",
        )
        job, _ = await create(
            tx,
            services,
            type="job",
            title="Check the gas boiler (F.28)",
            owner_type="vendor",
            owner_ref="1",
            fault_id=boiler["id"],
            unit_id=LOFT_31,
            trade="heating",
            planned_at=services.now().replace(hour=15),
        )
        rsv = await tx.get(reservations, "rsv-15376f762a54")
        await add_update(
            tx,
            job["id"],
            by="1",
            kind="note",
            body={
                "note": f"Called {rsv['guest_name']} on {rsv['guest_phone'] or '+49 151 000000'} "
                f"({rsv['guest_email']}); she has asthma, please hurry."
            },
            at=services.now(),
        )
        other, _ = await open_fault(
            tx,
            services,
            kind="fault",
            scope="unit",
            scope_id=KANALBLICK_LOFT,
            symptom="Washing machine does not spin",
            family="washing_machine",
        )
        kanal_job = await tx.first(
            tx.select(tickets, tickets.c.unit_id == KANALBLICK_LOFT, tickets.c.trade == "appliance")
        )
    return {
        "boiler": boiler["id"],
        "job": job["id"],
        "other": other["id"],
        "kanal_job": kanal_job["id"],
    }


async def test_home_lists_only_own_flats_and_devices(app_client):
    client, _ = app_client
    r = await client.get("/api/v1/property", headers=PM_LINDENHOF)
    assert r.status_code == 200
    body = r.json()
    assert [p["property_id"] for p in body["properties"]] == [LINDENHOF]
    flats = {f["name"] for f in body["properties"][0]["flats"]}
    assert flats == {
        "Lindenhof Studio 11",
        "Lindenhof Balcony 21",
        "Lindenhof Garden Flat 02",
        "Lindenhof Loft 31",
    }
    flags = {d["name"]: d["flag"] for d in body["device_flags"]}
    assert flags.get("Lindenhof 11") == "low_battery"
    devices = (await client.get("/api/v1/property/devices", headers=PM_LINDENHOF)).json()["items"]
    assert {d["name"] for d in devices} == {
        "Lindenhof gate",
        "Lindenhof front building door",
        "Lindenhof back building door",
        "Lindenhof 11",
        "Lindenhof 21",
        "Lindenhof 02",
        "Lindenhof 31",
    }
    rules = (await client.get("/api/v1/property/rules", headers=PM_LINDENHOF)).json()["items"]
    assert rules == [
        {
            "property_id": LINDENHOF,
            "property_name": "Lindenhof",
            "consent_threshold_eur": 300,
            "entry_rule": "announce_visits",
            "preferred_contact": "email",
        }
    ]
    r = await client.get("/api/v1/property", headers=actor("guest", "g", reservation_ids=[]))
    assert r.status_code == 403


async def test_issues_history_quotes_and_scope(app_client):
    client, services = app_client
    ids = await _seed_issues(services)
    r = await client.get("/api/v1/property/issues", headers=PM_LINDENHOF)
    assert r.status_code == 200
    issues = {i["id"]: i for i in r.json()["items"]}
    boiler = issues[f"f-{ids['boiler']}"]
    assert boiler["unit_name"] == "Lindenhof Loft 31"
    assert boiler["status"] == "open"
    # Pack history: F.28 on Loft 31 twice before (11 and 12 November).
    assert boiler["times_before"] == 2
    assert boiler["next_step"].startswith("Visit planned")
    assert f"f-{ids['other']}" not in issues
    pack_repair = next(
        i for i in issues.values() if i["summary"] == "No heating, gas boiler shows F.28"
    )
    assert pack_repair["times_before"] == 1
    assert pack_repair["status"] == "closed"
    assert any("Ignition electrode" in w["text"] for w in pack_repair["what_was_done"])

    detail = (
        await client.get(f"/api/v1/property/issues/f-{ids['boiler']}", headers=PM_LINDENHOF)
    ).json()
    assert detail["quotes"] and detail["quotes"][0]["amount_eur"] == 4380.0
    assert detail["quotes"][0]["from"] == "Haustechnik Kowalczyk"
    assert {v["vendor"] for v in detail["visits"]} >= {"Haustechnik Kowalczyk"}
    assert any(v["ticket_id"] == ids["job"] for v in detail["visits"])

    for path in (
        f"/api/v1/property/issues/f-{ids['other']}",
        f"/api/v1/property/issues/t-{ids['kanal_job']}",
    ):
        r = await client.get(path, headers=PM_LINDENHOF)
        assert r.status_code == 404, path
    r = await client.get(f"/api/v1/property/issues/f-{ids['boiler']}", headers=PM_KANALBLICK)
    assert r.status_code == 404
    r = await client.get(f"/api/v1/property/issues/f-{ids['other']}", headers=PM_KANALBLICK)
    assert r.status_code == 200


async def test_no_guest_data_in_any_property_payload(app_client):
    client, services = app_client
    ids = await _seed_issues(services)
    async with services.db.tx() as tx:
        t = await decisions.request(
            tx,
            services,
            kind="owner_consent",
            title="Replace the boiler in Loft 31",
            approver_type="property_manager",
            approver_ref="7744564f62565b04b93a2314",
            why="Third F.28 this month; Jessica Garcia is cold.",
            amount_eur=4380,
            unit_id=LOFT_31,
            property_ids=[LINDENHOF],
            fault_id=ids["boiler"],
        )
        await tx.execute(
            sa.update(ticket_updates)
            .where(ticket_updates.c.ticket_id == ids["job"])
            .values(at=services.now())
        )
    terms = await _lindenhof_guest_terms(services)
    assert terms
    paths = [
        "/api/v1/property",
        "/api/v1/property/issues",
        f"/api/v1/property/issues/f-{ids['boiler']}",
        "/api/v1/property/consents",
        "/api/v1/property/devices",
        "/api/v1/property/reports",
        "/api/v1/property/rules",
    ]
    for path in paths:
        r = await client.get(path, headers=PM_LINDENHOF)
        assert r.status_code == 200, path
        leaks = [
            term
            for term in terms
            if re.search(r"(?<![\w@.])" + re.escape(term) + r"(?![\w@])", r.text)
        ]
        assert leaks == [], (path, leaks)
        assert "asthma" not in r.text.lower(), path
    consent = (await client.get("/api/v1/property/consents", headers=PM_LINDENHOF)).json()["items"]
    assert [c["id"] for c in consent] == [t["id"]]
    assert "[guest]" in consent[0]["why"]


async def test_consent_in_writing_only_with_yes_on_the_dashboard(app_client):
    client, services = app_client
    async with services.db.tx() as tx:
        t = await decisions.request(
            tx,
            services,
            kind="owner_consent",
            title="Replace the boiler in Loft 31",
            approver_type="property_manager",
            approver_ref="7744564f62565b04b93a2314",
            question="May we replace the boiler for 4,380 EUR?",
            amount_eur=4380,
            unit_id=LOFT_31,
            property_ids=[LINDENHOF],
            extra={"quote_ref": "eml:521d6787-9c6b-4b4b-a3f9-3f61714bd89f"},
        )
    url = f"/api/v1/property/consents/{t['id']}"
    r = await client.post(url, json={"answer": "yes"}, headers=PM_KANALBLICK)
    assert r.status_code == 404
    r = await client.post(url, json={"answer": "call_me", "note": "Ring me"}, headers=PM_LINDENHOF)
    assert r.status_code == 200
    assert r.json()["status"] == "open"
    async with services.db.tx() as tx:
        assert (await tx.get(tickets, t["id"]))["status"] == "open"
    # A callback request survives reload and reaches another open browser without authorizing work.
    from app.api.ui.stream import project

    boot = (await client.get("/api/v1/bootstrap")).json()
    approval = next(a for a in boot["ownerApprovals"] if a["id"] == str(t["id"]))
    assert approval["status"] == "call_requested" and approval["decisionNote"] == "Ring me"
    assert approval["ownerActorSub"] == t["owner_ref"] and approval["propertyId"] == LINDENHOF
    update = next(e for e in services.bus.recent("ticket.updated") if e.body["id"] == t["id"])
    assert ("approval.updated", approval) in await project(services, update)
    listed = (await client.get("/api/v1/property/consents", headers=PM_LINDENHOF)).json()["items"]
    assert listed[0]["status"] == "open" and listed[0]["amount_eur"] == 4380
    assert listed[0]["quote_ref"] == "eml:521d6787-9c6b-4b4b-a3f9-3f61714bd89f"
    r = await client.post(url, json={"answer": "yes"}, headers=PM_LINDENHOF)
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "step_up_required"
    r = await client.post(url, json={"answer": "yes"}, headers=PM_LINDENHOF_STEP_UP)
    assert r.status_code == 200 and r.json()["status"] == "decided"
    async with services.db.tx() as tx:
        row = await tx.get(tickets, t["id"])
    assert row["status"] == "decided"
    assert row["result"]["answer"] == "yes" and row["result"]["how"] == "dashboard"
    r = await client.post(url, json={"answer": "no"}, headers=PM_LINDENHOF_STEP_UP)
    assert r.status_code == 409
