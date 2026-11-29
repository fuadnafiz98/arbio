from conftest import ADMIN_OPS, SERVICE, actor
from fastapi.testclient import TestClient


def test_live_call_reports_confirmed_vendor_acceptance(engine_env, monkeypatch):
    from app.main import app

    async def stream_speech(services, text):
        yield b"\0\0" * 48

    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setattr("app.voice.socket.stream_speech", stream_speech)
    vendor = actor("vendor", "vendor:1", vendor_id=1)

    with TestClient(app) as client:
        assert client.post("/api/v1/sim/load", headers=SERVICE).is_success
        response = client.post(
            "/api/v1/voice/sessions",
            json={"reservationId": "rsv-3eeb36b503f1", "callKind": "ai_voice"},
        )
        assert response.is_success, response.text
        call = response.json()
        case_id = int(call["session"]["caseId"])

        with client.websocket_connect(call["wsUrl"]) as guest:
            assert guest.receive_json()["type"] == "session_ready"
            assert guest.receive_json()["speaker"] == "ai"
            assert guest.receive_bytes()[0] == 2
            assert guest.receive_json()["status"] == "IDLE"

            for title, linked_case, brief in (
                ("Request a written estimate", case_id, {"quote_required": True}),
                ("Inspect a different property", None, {}),
                ("Inspect the source of the leak", case_id, {}),
            ):
                offered = client.post(
                    "/api/v1/tickets",
                    headers=ADMIN_OPS,
                    json={
                        "type": "job",
                        "title": title,
                        "owner_type": "vendor",
                        "owner_ref": "1",
                        "case_id": linked_case,
                        "brief": brief,
                    },
                )
                assert offered.is_success, offered.text
                ticket_id = offered.json()["id"]
                if title == "Inspect the source of the leak":
                    handoff = client.post(
                        f"/api/v1/voice/sessions/{call['sessionId']}/handoff", json={}
                    )
                    assert handoff.json()["status"] == "handoff_ringing"
                    assert guest.receive_json()["status"] == "handoff_ringing"
                accepted = client.post(
                    f"/api/v1/vendor/tickets/{ticket_id}/accept", headers=vendor, json={}
                )
                assert accepted.is_success, accepted.text

            update = guest.receive_json()
            assert update["type"] == "transcript"
            assert update["speaker"] == "ai"
            assert (
                update["text"] == "A technician has accepted the job. Thank you for your patience."
            )
            assert guest.receive_bytes()[0] == 2
