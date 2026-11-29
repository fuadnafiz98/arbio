import json
from datetime import timedelta

import pytest
from conftest import SERVICE, actor
from fastapi.testclient import TestClient
from sqlalchemy.dialects.postgresql import Range

from app.db.models import tickets, vendor_time_off, vendor_workers, vendors
from app.routing.leak import ASSESSMENT_SKILL, LEAK_ASSESSMENT, active_leak_excerpt
from app.vendors.match import place_of

STAY = "rsv-3eeb36b503f1"
UNIT = "unt-a80ad179fd0b"
REPORT = (
    "There's water coming up through the bathroom floor. We're safe, but it's spreading into "
    "the hallway. Can someone take a look now?"
)


@pytest.mark.parametrize(
    ("message", "active"),
    [
        (REPORT, True),
        ("Water is pouring from the ceiling into the bathroom.", True),
        ("Wasser dringt durch den Boden im Bad.", True),
        ("The bathroom tap is dripping.", False),
        ("Water was coming through the bathroom floor yesterday.", False),
        ("If water comes through the bathroom floor, what should I do?", False),
        ("Water is running into the floor drain in the bathroom.", False),
        ("Water is leaking through the floor in the common hallway.", False),
    ],
)
def test_assessment_requires_an_active_leak_inside_the_flat(message, active):
    assert bool(active_leak_excerpt(message)) == active


async def roster(services):
    async with services.db.tx() as tx:
        team = await tx.one(tx.select(vendors, vendors.c.name == "Arbio Field Ops Berlin"))
        sophie = await tx.one(tx.select(vendor_workers, vendor_workers.c.name == "Sophie Wendt"))
        lukas = await tx.one(tx.select(vendor_workers, vendor_workers.c.name == "Lukas Wendt"))
        place = await place_of(tx, UNIT)
        assert place.lat is not None and place.lon is not None
        await tx.set(vendor_workers, sophie["id"], base_lat=place.lat + 0.08, base_lon=place.lon)
        await tx.set(vendor_workers, lukas["id"], base_lat=place.lat + 0.06, base_lon=place.lon)
        nearest = await tx.insert(
            vendor_workers,
            {
                "vendor_id": team["id"],
                "name": "Test Technician Near",
                "base_lat": place.lat + 0.01,
                "base_lon": place.lon,
                "skills": [ASSESSMENT_SKILL],
            },
        )
        unavailable = await tx.insert(
            vendor_workers,
            {
                "vendor_id": team["id"],
                "name": "Test Technician Off Shift",
                "base_lat": place.lat,
                "base_lon": place.lon,
                "skills": [ASSESSMENT_SKILL],
            },
        )
        await tx.insert(
            vendor_time_off,
            {
                "vendor_id": team["id"],
                "worker_id": unavailable["id"],
                "period": Range(services.now(), services.now() + timedelta(hours=2)),
            },
        )
        await tx.insert(
            vendor_workers,
            {
                "vendor_id": team["id"],
                "name": "Test Worker Without Qualification",
                "base_lat": place.lat,
                "base_lon": place.lon,
            },
        )
    return team["id"], nearest["id"], sophie["id"]


async def assessment(services, case_id):
    async with services.db.tx() as tx:
        return await tx.one(
            tx.select(tickets, tickets.c.case_id == case_id, tickets.c.type == "job")
        )


def ai_transcript(socket, expected):
    for _ in range(16):
        received = socket.portal.start_task_soon(socket._send_rx.receive)
        try:
            frame = received.result(timeout=10)
        finally:
            received.cancel()
        data = json.loads(frame["text"]) if frame.get("text") else {}
        if data.get("speaker") == "ai" and expected in data.get("text", ""):
            return
    raise AssertionError(f"Call did not say {expected!r}")


def test_guest_call_dispatches_assessment_and_owner_releases_paid_repair(engine_env, monkeypatch):
    from app.main import app

    async def stream_speech(services, text):
        yield b"\0\0" * 48

    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setenv("RUN_BACKGROUND", "true")
    monkeypatch.setattr("app.voice.socket.stream_speech", stream_speech)

    with TestClient(app) as client:
        assert client.post("/api/v1/sim/load", headers=SERVICE).is_success
        services = app.state.services
        vendor_id, worker_id, other_worker_id = client.portal.call(roster, services)
        technician = actor("vendor", "assigned-tech", vendor_id=vendor_id, worker_id=worker_id)
        colleague = actor("vendor", "other-tech", vendor_id=vendor_id, worker_id=other_worker_id)
        call = client.post(
            "/api/v1/voice/sessions", json={"reservationId": STAY, "callKind": "ai_voice"}
        ).json()
        case_id = int(call["session"]["caseId"])

        with client.websocket_connect(call["wsUrl"]) as guest:
            assert guest.receive_json()["type"] == "session_ready"
            assert guest.receive_json()["speaker"] == "ai"
            assert guest.receive_bytes()[0] == 2
            assert guest.receive_json()["status"] == "IDLE"
            guest.send_json({"type": "text_input", "text": REPORT})
            ai_transcript(guest, "assess the water leak")

            job = client.portal.call(assessment, services, case_id)
            ticket_id = job["id"]
            assert (job["source"], job["kind"], job["status"]) == (
                "engine",
                LEAK_ASSESSMENT,
                "offered",
            )
            assert job["worker_id"] == worker_id
            assert job["budget_ceiling_eur"] == 0
            assert not any(
                card["caseId"] == str(case_id)
                for card in client.get("/api/v1/bootstrap").json()["ownerApprovals"]
            )
            pager = client.get("/api/v1/stream?once=true").text
            assert "event: job.updated" in pager
            assert f'"ticketId": {ticket_id}' in pager
            assert '"assessmentOnly": true' in pager

            job_url = f"/api/v1/vendor/tickets/{ticket_id}"
            assert client.get(job_url, headers=colleague).status_code == 404
            assert client.post(f"{job_url}/accept", headers=colleague, json={}).status_code == 404
            accepted = client.post(f"{job_url}/accept", headers=technician, json={})
            assert accepted.status_code == 200, accepted.text
            assert accepted.json()["status"] == "accepted"
            assert accepted.json()["worker_id"] == worker_id
            ai_transcript(guest, "A technician has accepted the leak assessment.")

        repeat = client.post(f"/api/v1/conversations/{STAY}/messages", json={"body": REPORT})
        assert repeat.is_success, repeat.text
        from app.events.worker import drain

        client.portal.call(drain, services)
        assert client.portal.call(assessment, services, case_id)["id"] == ticket_id

        detail = client.get(job_url, headers=technician)
        assert detail.is_success, detail.text
        assert detail.json().get("how_to_get_in") is None
        assert client.post(f"{job_url}/done", headers=technician, json={}).status_code == 409
        for amount in (120, 650):
            quote = client.post(
                f"{job_url}/update",
                headers=technician,
                json={"cost_estimate_eur": amount, "note": "Replace and test the leaking pipe."},
            )
            assert quote.is_success, quote.text
            assert quote.json()["status"] == "on_hold"
            assert quote.json()["decision_ticket_id"]
        snapshot = client.get("/api/v1/bootstrap").json()
        [approval] = [
            card
            for card in snapshot["ownerApprovals"]
            if card["caseId"] == str(case_id) and card["status"] == "pending"
        ]
        assert approval["amountEur"] == 650
        assert client.post(f"{job_url}/done", headers=technician, json={}).status_code == 409
        owner = actor(
            "property_manager",
            approval["ownerActorSub"],
            property_ids=[approval["propertyId"]],
            step_up=True,
        )
        consent = client.post(
            f"/api/v1/property/consents/{approval['id']}", headers=owner, json={"answer": "yes"}
        )
        assert consent.is_success, consent.text
        job = client.portal.call(assessment, services, case_id)
        assert job["status"] == "accepted"
        assert job["budget_ceiling_eur"] == 650
        assert job["brief"]["quote"]["authorization"] == "owner_consent"
        entry = client.post(f"{job_url}/request-entry", headers=technician, json={})
        assert entry.is_success, entry.text
        assert entry.json()["status"] == "open"
