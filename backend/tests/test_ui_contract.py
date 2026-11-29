"""The existing frontend consumes these routes without an identity header."""

import json
from pathlib import Path

import pytest

from app.api.ui.schema import BootstrapPayload
from app.replay import sim

pytestmark = pytest.mark.anyio
SNAPSHOT = Path(__file__).resolve().parents[2] / "arbio-ui/apps/web/src/data/arbio-snapshot.json"


async def test_bootstrap_contract(app_client):
    client, services = app_client
    await sim.startup_sweep(services)
    response = await client.get("/api/v1/bootstrap")
    assert response.status_code == 200, response.text
    data = response.json()
    payload = BootstrapPayload.model_validate(data)
    assert payload.cases
    assert all(code.code.startswith("vault:") for code in payload.access_codes)
    pack = json.loads((services.settings.pack_path / "smart_locks.json").read_text())
    assert all(code["code"] not in response.text for code in pack["accessCodes"])

    snapshot = json.loads(SNAPSHOT.read_text())
    keys = {
        "units": "resourceId",
        "reservations": "resourceId",
        "smartLocks": "resourceId",
        "accessCodes": "resourceId",
        "conversations": "id",
        "jobs": "jobId",
        "knowledge": "resourceId",
        "emails": "id",
        "people": "_id",
        "situations": "id",
    }
    for section, id_key in keys.items():
        found = {item[id_key]: item for item in data[section]}
        for item in snapshot[section]:
            current = found[item[id_key]]
            assert set(item) <= set(current), (section, item[id_key], set(item) - set(current))
            assert_contract_shape(item, current, (section, item[id_key]))
    for section, fields in {
        "units": ("name", "sku", "city", "bedrooms", "bathrooms", "maxOccupancy"),
        "reservations": ("unitResourceId", "arrivalDate", "departureDate", "listingName"),
        "smartLocks": ("provider", "externalId", "type", "deviceKind", "hasKeypad"),
        "knowledge": ("status", "aiEligible", "title", "tags"),
        "people": ("name", "type", "attributes", "contacts"),
        "situations": ("title", "refs"),
    }.items():
        id_key = keys[section]
        found = {item[id_key]: item for item in data[section]}
        for item in snapshot[section]:
            for field in fields:
                assert found[item[id_key]][field] == item[field], (section, item[id_key], field)


def assert_contract_shape(expected, actual, path):
    if expected is None:
        return
    expected_type = (int, float) if type(expected) in (int, float) else type(expected)
    assert isinstance(actual, expected_type), path
    if isinstance(expected, dict):
        missing = expected.keys() - actual.keys()
        assert not missing, (*path, missing)
        for field, value in expected.items():
            assert_contract_shape(value, actual[field], (*path, field))
    elif isinstance(expected, list) and all(
        isinstance(item, dict) and "id" in item for item in expected
    ):
        by_id = {item["id"]: item for item in actual if isinstance(item, dict) and "id" in item}
        for item in expected:
            assert item["id"] in by_id, (*path, item["id"])
            assert_contract_shape(item, by_id[item["id"]], (*path, item["id"]))


async def test_guest_message_stream_and_staff_inbox(app_client, tmp_path, monkeypatch):
    import asyncio

    from app.events.worker import run_forever

    client, services = app_client
    monkeypatch.setattr(services.settings, "upload_dir", tmp_path)
    rid = "rsv-3eeb36b503f1"
    queue = services.bus.subscribe()
    worker = asyncio.create_task(run_forever(services, interval=0.01))
    try:
        response = await client.post(
            f"/api/v1/conversations/{rid}/messages",
            data={"body": "The boiler displays F.28 and the apartment is cold."},
            files={"files": ("boiler.jpg", b"\xff\xd8\xff\xe0test", "image/jpeg")},
        )
        assert response.status_code == 200, response.text
        data = response.json()
        message = data["guestMessage"]
        assert message["isIncoming"] and data["case"]["id"]
        assert message["reservationResourceId"] == rid
        assert message["deliveryStatus"] == "delivered"
        async with asyncio.timeout(10):
            while True:
                item = await queue.get()
                if item.type == "turn.completed" and int(message["id"]) in item.body["message_ids"]:
                    assert item.body["status"] == "done"
                    break
        photo = await client.get(message["attachments"][0]["url"])
        assert photo.content.startswith(b"\xff\xd8\xff")
        conv = message["conversationId"]
        marked = await client.post(f"/api/v1/conversations/{conv}/read")
        assert marked.status_code == 200 and marked.json()["hasUnreadMessages"] is False
        card = await client.post(f"/api/v1/conversations/{conv}/copilot-draft")
        assert card.status_code == 200 and card.json()["conversationId"] == conv
        reply = await client.post(
            f"/api/v1/conversations/{conv}/agent-reply",
            json={"body": "Thank you for letting us know.", "senderName": "Lena Hartmann"},
        )
        assert reply.status_code == 200, reply.text
        staff_message = reply.json()["message"]
        assert staff_message["authorKind"] == "human_staff"
        async with asyncio.timeout(10):
            while True:
                item = await queue.get()
                if item.type == "message.updated" and item.body["id"] == int(staff_message["id"]):
                    break
        stream = await client.get("/api/v1/stream?once=true&heartbeatSec=1")
        events = [
            (lines[-2].removeprefix("event: "), json.loads(lines[-1].removeprefix("data: ")))
            for frame in stream.text.strip().split("\n\n")
            if (lines := frame.splitlines())
        ]
        assert events[0][0] == "connected"
        assert any(
            kind == "message.updated"
            and payload["id"] == staff_message["id"]
            and payload["deliveryStatus"] == "delivered"
            for kind, payload in events
        )
        first = next(
            i
            for i, (kind, payload) in enumerate(events)
            if kind == "message.created" and payload["id"] == message["id"]
        )
        complete = next(
            i
            for i, (kind, payload) in enumerate(events[first:], first)
            if (
                kind == "agent.activity"
                and payload["reservationId"] == rid
                and payload["phase"] == "complete"
            )
        )
        assert any(
            kind == "case.updated" and payload["id"] == data["case"]["id"]
            for kind, payload in events[complete:]
        )
        if data["aiReply"]:
            assert any(
                kind == "agent.stream" and payload["done"]
                for kind, payload in events[first:complete]
            )
    finally:
        services.bus.unsubscribe(queue)
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)


async def test_lock_gate_and_dev_identity(app_client):
    client, services = app_client
    failure = await client.post("/api/v1/locks/sml-a8eb8ee4c426/unlock")
    assert failure.status_code == 200, failure.text
    assert failure.json()["unlocked"] is False
    unlocked = await client.post("/api/v1/locks/sml-f0c86cef95ce/unlock")
    assert unlocked.status_code == 200, unlocked.text
    assert unlocked.json()["lock"]["lockState"] == "unlocked"
    from app.db.models import decisions

    async with services.db.tx() as tx:
        log = await tx.all(tx.select(decisions, decisions.c.tool == "remote_unlock"))
    assert len(log) == 2 and all(row["actor"] == services.settings.ui_staff_sub for row in log)
    services.settings.auth_mode = "jwt"
    assert (await client.get("/api/v1/bootstrap")).status_code == 404
    assert (await client.get("/api/v1/stream?once=true")).status_code == 404


@pytest.mark.parametrize("want_audio_reply", [False, True])
async def test_voice_note_stores_transcript_and_replies_in_requested_format(
    app_client, monkeypatch, tmp_path, want_audio_reply
):
    import asyncio

    from app.events.worker import run_forever

    async def synthesize(services, text):
        assert want_audio_reply
        assert text
        return b"\0\0" * 48

    client, services = app_client
    monkeypatch.setattr(services.settings, "upload_dir", tmp_path)
    monkeypatch.setattr("app.voice.models.synthesize", synthesize)
    worker = asyncio.create_task(run_forever(services, interval=0.01))
    try:
        form = {"transcriptHint": "What time is checkout?"}
        if want_audio_reply:
            form["wantAudioReply"] = "true"
        response = await client.post(
            "/api/v1/conversations/rsv-7d4f21c4d58c/voice-notes",
            data=form,
            files={"audio": ("note.wav", b"RIFF clip", "audio/wav")},
        )
        assert response.status_code == 200, response.text
        result = response.json()
        assert result["transcript"] == "What time is checkout?"
        assert result["guestMessage"]["modality"] == "voice_note"
        assert result["aiReply"]
        if want_audio_reply:
            media = await client.get(result["aiAudioUrl"])
            assert media.status_code == 200 and media.content.startswith(b"RIFF")
        else:
            assert result["aiAudioUrl"] is None
    finally:
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)


def test_live_call_handoff_and_summary(engine_env, monkeypatch):
    from conftest import SERVICE
    from fastapi.testclient import TestClient

    from app.main import app

    monkeypatch.setenv("RUN_BACKGROUND", "true")

    async def stream_speech(services, text):
        yield b"\0\0" * 48

    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setattr("app.voice.socket.stream_speech", stream_speech)
    with TestClient(app) as client:
        loaded = client.post("/api/v1/sim/load", headers=SERVICE)
        assert loaded.status_code == 200, loaded.text
        created = client.post(
            "/api/v1/voice/sessions",
            json={
                "reservationId": "rsv-198d6c3f0eda",
                "callKind": "ai_video",
                "cameraEnabled": True,
            },
        )
        assert created.status_code == 201, created.text
        data = created.json()
        sid = data["sessionId"]
        assert data["session"]["sessionId"] == sid
        with client.websocket_connect(data["wsUrl"]) as guest:
            assert guest.receive_json()["type"] == "session_ready"
            greeting = guest.receive_json()
            assert greeting["type"] == "transcript"
            assert "Hello Daniel" in greeting["text"]
            assert "Arbio AI Concierge" in greeting["text"]
            assert "save a transcript" in greeting["text"]
            assert guest.receive_bytes()[0] == 2
            assert guest.receive_json()["status"] == "IDLE"
            request = client.post(
                f"/api/v1/voice/sessions/{sid}/handoff", json={"reason": "guest_requested"}
            )
            assert request.json()["status"] == "handoff_ringing"
            accepted = client.post(f"/api/v1/voice/sessions/{sid}/accept")
            assert accepted.json()["status"] == "handoff_ringing"
            assert accepted.json()["session"]["handoffStatus"] == "acknowledged"
            assert accepted.json()["session"]["answeredAt"] is None
            with client.websocket_connect(accepted.json()["wsUrl"]) as operator:
                ready = operator.receive_json()
                assert ready["type"] == "session_ready"
                assert ready["status"] == "active_human"
                assert ready["answeredAt"]
                assert operator.receive_json()["status"] == "IDLE"
                guest.send_bytes(b"\x01\x01\x02")
                assert operator.receive_bytes() == b"\x03\x01\x02"
                operator.send_json({"type": "end_call"})
                for _ in range(4):
                    frame = operator.receive_json()
                    if frame["type"] == "call_ended":
                        assert frame["summaryMessageId"]
                        break
                else:
                    pytest.fail("The call did not emit its summary")
        boot = client.get("/api/v1/bootstrap").json()
        assert all(session["sessionId"] != sid for session in boot["activeCalls"])
        assert any(
            message["body"].startswith("Call ended.")
            for conv in boot["conversations"]
            for message in conv["messages"]
        )


async def test_consent_decides_existing_guest_ticket(app_client):
    from app.cases.service import ensure_case
    from app.db.models import tickets
    from app.tickets.decisions import request

    client, services = app_client
    rid = "rsv-03585cf0370c"
    async with services.db.tx() as tx:
        case, _ = await ensure_case(tx, services, reservation_id=rid)
        consent = await request(
            tx,
            services,
            kind="guest_consent",
            title="May we enter your flat?",
            approver_type="guest",
            approver_ref=rid,
            reservation_id=rid,
            case_ids=[case["id"]],
            extra={"consent_kind": "entry"},
        )
    url = f"/api/v1/cases/{case['id']}/consent"
    body = {"reservationResourceId": rid, "kind": "entry", "termsSummary": consent["title"]}
    assert (await client.post(url, json={**body, "kind": "move"})).status_code == 409
    response = await client.post(url, json=body)
    assert response.status_code == 200, response.text
    assert response.json()["consent"]["sourceKind"] == "button"
    assert response.json()["case"]["id"] == str(case["id"])
    assert (await client.post(url, json=body)).status_code == 409
    async with services.db.tx() as tx:
        decided = await tx.get(tickets, consent["id"])
    assert decided["status"] == "decided"
    assert decided["result"]["answer"] == "yes"
