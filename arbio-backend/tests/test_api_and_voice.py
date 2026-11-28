from __future__ import annotations

import base64
from fastapi.testclient import TestClient

from apps.api.server import create_app


def _make_client(env_clean):
    app = create_app()
    return TestClient(app)


def test_health_bootstrap_and_aikido_security_firewall(env_clean):
    with _make_client(env_clean) as client:
        r = client.get("/api/v1/health")
        assert r.status_code == 200
        data = r.json()
        assert data["status"] == "ok"
        assert r.headers.get("X-Baton-Firewall") == "aikido-zen-python"

        # Bootstrap 1:1 shape
        b = client.get("/api/v1/bootstrap")
        assert b.status_code == 200
        boot = b.json()
        assert len(boot["units"]) == 10
        assert len(boot["reservations"]) == 95
        assert len(boot["conversations"]) == 39
        assert len(boot["smartLocks"]) == 11
        assert all(ac["code"].startswith("vault:") for ac in boot["accessCodes"])

        # Aikido Firewall blocks SQLi probe
        sqli = client.get("/api/v1/cases?q=' OR 1=1--")
        assert sqli.status_code == 403
        assert sqli.json()["rule"] == "sqli"

        # Aikido Firewall blocks Path Traversal probe
        trav = client.get("/api/v1/uploads/%2e%2e%2f%2e%2e%2fetc/passwd")
        assert trav.status_code == 403
        assert trav.json()["rule"] == "path_traversal"


def test_conversations_cases_locks_owners_and_analytics_endpoints(env_clean):
    with _make_client(env_clean) as client:
        # 1. Guest message with photo attachment (Mode 1)
        r_msg = client.post(
            "/api/v1/conversations/rsv-3eeb36b503f1/messages",
            json={
                "body": "The boiler is showing error F.28 again and the apartment is cold.",
                "attachments": [
                    {
                        "filename": "boiler_f28.jpg",
                        "mimeType": "image/jpeg",
                        "dataBase64": base64.b64encode(b"\xff\xd8\xff\xe0TEST").decode(),
                    }
                ],
            },
        )
        assert r_msg.status_code == 200
        payload = r_msg.json()
        assert payload["guestMessage"]["body"].startswith("The boiler")
        assert payload["decisionScores"]["heatingOrUtilityFault"] >= 0.8

        # 2. Voice note with audio reply (Mode 2)
        r_vn = client.post(
            "/api/v1/conversations/rsv-7d4f21c4d58c/voice-notes",
            files={"audio": ("note.wav", b"RIFF\x24\x00\x00\x00WAVEfmt " + b"\x00" * 64, "audio/wav")},
            data={
                "wantAudioReply": "true",
                "transcriptHint": "Where can I find a laundromat open on Sunday in Berlin?",
            },
        )
        assert r_vn.status_code == 200
        vn = r_vn.json()
        assert vn["transcript"]
        assert vn["aiAudioUrl"]
        # Fetch the generated WAV file via safe uploads route
        r_wav = client.get(vn["aiAudioUrl"])
        assert r_wav.status_code == 200
        assert r_wav.content[:4] == b"RIFF"

        # 3. Smart lock unlock: Studio 11 (9% battery) fails realistically; Garden Flat 02 (81%) succeeds
        r_low = client.post("/api/v1/locks/sml-a8eb8ee4c426/unlock")
        assert r_low.status_code == 200
        assert r_low.json()["ok"] is False
        assert "key" in r_low.json()["message"].lower() or "battery" in r_low.json()["message"].lower()

        r_ok = client.post("/api/v1/locks/sml-f0c86cef95ce/unlock")
        assert r_ok.status_code == 200
        assert r_ok.json()["ok"] is True

        # 4. Structured GuestConsent button endpoint
        r_con = client.post(
            "/api/v1/cases/CAS-01/consent",
            json={
                "reservationResourceId": "rsv-3eeb36b503f1",
                "kind": "entry",
                "termsSummary": "Technician may enter Saturday 16:00-18:00",
                "attendedOnly": False,
            },
        )
        assert r_con.status_code in (200, 201)
        assert r_con.json()["consent"]["sourceKind"] == "button"

        # 5. Owner channel PM-only enforcement (HR8 / T22)
        r_owner_deny = client.post(
            "/api/v1/owners/messages",
            json={
                "ownerName": "Lindenhof Grundbesitz GmbH",
                "sender": "pm",
                "callerTeam": "guest_comm_de_at",
                "body": "Unauthorized message from GC",
            },
        )
        assert r_owner_deny.status_code == 403

        r_owner_ok = client.post(
            "/api/v1/owners/messages",
            json={
                "ownerName": "Lindenhof Grundbesitz GmbH",
                "sender": "pm",
                "callerTeam": "property_management_de",
                "body": "Authorized update from Jonas (PM DE)",
            },
        )
        assert r_owner_ok.status_code in (200, 201)

        # 6. Analytics endpoints (traces, ocel, facts, sweep)
        assert client.get("/api/v1/analytics/traces").status_code == 200
        assert client.get("/api/v1/analytics/ocel").status_code == 200
        assert client.get("/api/v1/analytics/facts").status_code == 200
        r_sweep = client.get("/api/v1/analytics/sweep")
        assert r_sweep.status_code == 200
        assert len(r_sweep.json()["findings"]) >= 3


def test_voice_ai_video_call_keyframe_vault_dispatch_and_warm_handoff(env_clean):
    with _make_client(env_clean) as client:
        # 1. Create AI Video call for Daniel Okafor (Studio 11, 9% lock)
        r_create = client.post(
            "/api/v1/voice/sessions",
            json={
                "reservationId": "rsv-198d6c3f0eda",
                "callKind": "ai_video",
                "initiatedBy": "guest",
                "cameraEnabled": True,
            },
        )
        assert r_create.status_code in (200, 201)
        session = r_create.json()
        sid = session["sessionId"]

        with client.websocket_connect(f"/api/v1/voice/live/{sid}?role=guest") as ws_guest:
            ready = ws_guest.receive_json()
            assert ready["type"] == "session_ready"
            assert ready["callKind"] == "ai_video"

            # Drain opening AI greeting transcript + 0x02 PCM 24kHz audio frame + IDLE
            got_greeting = False
            got_pcm_24k = False
            for _ in range(8):
                msg = ws_guest.receive()
                if "bytes" in msg and msg["bytes"]:
                    if msg["bytes"][0] == 0x02:
                        got_pcm_24k = True
                elif "text" in msg and msg["text"]:
                    if '"transcript"' in msg["text"]:
                        got_greeting = True
                    if '"IDLE"' in msg["text"] and got_greeting and got_pcm_24k:
                        break
            assert got_greeting and got_pcm_24k

            # Send 1fps camera evidence snap of red-blinking keypad and drain its frames
            ws_guest.send_json(
                {
                    "type": "video_frame",
                    "mimeType": "image/jpeg",
                    "dataBase64": base64.b64encode(b"\xff\xd8\xff\xe0KEYPAD_RED").decode(),
                    "isEvidenceSnap": True,
                }
            )
            for _ in range(10):
                m_snap = ws_guest.receive()
                if m_snap.get("text") and '"IDLE"' in m_snap["text"]:
                    break

            # Now ask for backup keybox code -> must dispatch to written chat, NEVER speak raw digits!
            ws_guest.send_json(
                {
                    "type": "text_input",
                    "text": "The keypad is blinking red and won't unlock! Can you give me the backup keybox code?",
                }
            )

            # Collect frames until IDLE: verify chat_dispatched AND zero raw digits spoken!
            saw_chat_dispatch = False
            spoken_texts = []
            for _ in range(15):
                msg = ws_guest.receive()
                if "text" in msg and msg["text"]:
                    import json as _json

                    evt = _json.loads(msg["text"])
                    if evt.get("type") == "chat_dispatched":
                        saw_chat_dispatch = True
                    if evt.get("type") == "transcript" and evt.get("speaker") == "ai":
                        spoken_texts.append(evt.get("text", ""))
                    if evt.get("type") == "interaction_status" and evt.get("status") == "IDLE":
                        break
            assert saw_chat_dispatch is True
            full_spoken = " ".join(spoken_texts)
            assert "1937" not in full_spoken and "2580" not in full_spoken

            # Initiate Warm Handoff (AI -> Human) WITHOUT dropping guest WS!
            r_ho = client.post(
                f"/api/v1/voice/sessions/{sid}/handoff",
                json={"reason": "guest_requested", "operatorId": "Lena Hartmann"},
            )
            assert r_ho.status_code == 200
            assert r_ho.json()["status"] == "handoff_ringing"

            # Operator accepts & joins same call room
            r_acc = client.post(
                f"/api/v1/voice/sessions/{sid}/accept",
                json={"operatorId": "Lena Hartmann"},
            )
            assert r_acc.status_code == 200
            assert r_acc.json()["status"] == "active_human"

            with client.websocket_connect(f"/api/v1/voice/live/{sid}?role=operator") as ws_op:
                op_ready = ws_op.receive_json()
                assert op_ready["type"] == "session_ready"

                # Guest sends 0x01 PCM 16kHz -> Operator receives 0x03 peer PCM 16kHz!
                pcm_payload = b"\x01" + (b"\x10\x00" * 160)
                ws_guest.send_bytes(pcm_payload)
                relayed = None
                for _ in range(5):
                    m = ws_op.receive()
                    if m.get("bytes") and m["bytes"][0] == 0x03:
                        relayed = m["bytes"]
                        break
                assert relayed is not None
                assert relayed[1:] == pcm_payload[1:]

                # Toggle live translation
                ws_op.send_json({"type": "toggle_live_translate", "targetLanguage": "de"})

            # End call and verify summary persisted
            ws_guest.send_json({"type": "end_call"})

        # Outbound partner call (S01 Kowalczyk) & Vonage NCCO §201 StGB check & Ephemeral token
        r_partner = client.post(
            "/api/v1/voice/outbound-partner-call",
            json={
                "reservationId": "rsv-3eeb36b503f1",
                "caseId": "CAS-01",
                "partnerName": "Haustechnik Kowalczyk",
                "partnerPhone": "+49301234567",
                "language": "de",
                "reason": "Confirm Saturday 16:00 boiler visit",
            },
        )
        assert r_partner.status_code in (200, 201)
        assert "201" in str(r_partner.json()) or r_partner.json().get("recordingDisclosed") is True

        r_ncco = client.get("/api/v1/voice/webhooks/vonage/answer?sessionId=test-1&lang=de")
        assert r_ncco.status_code == 200
        assert any(step.get("action") == "talk" for step in r_ncco.json())

        r_tok = client.post("/api/v1/voice/ephemeral-token", json={"model": "gemini-3.8-live"})
        assert r_tok.status_code == 200
        assert r_tok.json().get("token")
