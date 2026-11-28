from __future__ import annotations

import json
from fastapi.testclient import TestClient

from backend.app.main import create_merged_app


def test_stt_vocabulary_hr3_and_hr8_isolation(env_clean):
    with TestClient(create_merged_app()) as client:
        # Guest vocabulary: scoped strictly to their unit/stay; zero raw vault secrets; zero other guests
        r_guest = client.get("/api/v1/stt/vocabulary?role=guest&reservationId=rsv-3eeb36b503f1")
        assert r_guest.status_code == 200
        gdata = r_guest.json()
        assert gdata["count"] >= 10
        gblob = json.dumps(gdata["vocabulary"])
        assert "Loft 31" in gblob or "Lindenhof" in gblob
        assert "Camille Moreau" not in gblob  # HR8: no cross-guest PII
        for secret in ("1937", "2580", "3307", "8852", "50011", "4471#", "8124#"):
            assert secret not in gblob

        # Staff/admin vocabulary: includes complex street names, buildings, and vendors
        r_admin = client.get("/api/v1/stt/vocabulary?role=admin")
        assert r_admin.status_code == 200
        ablob = json.dumps(r_admin.json()["vocabulary"], ensure_ascii=False)
        assert "Haustechnik Kowalczyk" in ablob
        assert "Lindenhofer Straße 38" in ablob
        assert "HV Brandl" in ablob
        for secret in ("1937", "2580", "3307", "8852", "50011", "4471#", "8124#"):
            assert secret not in ablob


def test_stt_batch_transcribe_save_audio_toggle_and_polish(env_clean):
    with TestClient(create_merged_app()) as client:
        dummy_wav = b"RIFF\x24\x00\x00\x00WAVEfmt " + b"\x00" * 64

        # 1. saveAudio=false -> discards audio, resolves self-correction & entity casing
        r1 = client.post(
            "/api/v1/stt/transcribe",
            files={"audio": ("dictate.wav", dummy_wav, "audio/wav")},
            data={
                "mode": "smart",
                "contextPolish": "true",
                "saveAudio": "false",
                "role": "admin",
                "unitId": "unt-a80ad179fd0b",
                "transcriptHint": "Um call Tuesday wait no Saturday at 16:00 for haustechnik kowalczyk at lindenhofer straße 38",
            },
        )
        assert r1.status_code == 200
        d1 = r1.json()
        assert d1["audioSaved"] is False
        assert d1["audioUrl"] is None
        assert "Haustechnik Kowalczyk" in d1["text"]
        assert "Tuesday" not in d1["text"]
        assert "Saturday" in d1["text"]

        # 2. saveAudio=true -> saves WAV & returns playable /api/v1/uploads/audio/... URL
        r2 = client.post(
            "/api/v1/stt/transcribe",
            files={"audio": ("dictate.wav", dummy_wav, "audio/wav")},
            data={
                "mode": "smart",
                "saveAudio": "true",
                "role": "guest",
                "reservationId": "rsv-3eeb36b503f1",
                "transcriptHint": "The Vaillant boiler shows F.28 again.",
            },
        )
        assert r2.status_code == 200
        d2 = r2.json()
        assert d2["audioSaved"] is True
        assert d2["audioUrl"] and d2["audioUrl"].startswith("/api/v1/uploads/audio/")
        r_file = client.get(d2["audioUrl"])
        assert r_file.status_code == 200
        assert r_file.content[:4] == b"RIFF"

        # 3. Standalone /stt/polish with sourceText voice edit
        r3 = client.post(
            "/api/v1/stt/polish",
            json={
                "rawText": "add please call me on +49 170 555 8291",
                "sourceText": "Hi team, the heating in Loft 31 is cold.",
                "role": "guest",
                "reservationId": "rsv-3eeb36b503f1",
                "fieldType": "guest_message",
            },
        )
        assert r3.status_code == 200
        assert "+49 170 555 8291" in r3.json()["text"]
        assert "Loft 31" in r3.json()["text"]


def test_stt_live_websocket_dictation_and_optional_wav_save(env_clean):
    with TestClient(create_merged_app()) as client:
        with client.websocket_connect(
            "/api/v1/stt/live?role=admin&unitId=unt-a80ad179fd0b&saveAudio=true&contextPolish=true"
        ) as ws:
            ready = ws.receive_json()
            assert ready["type"] == "session_ready"
            assert ready["mode"] == "SMART"
            assert ready["replaceBufferOnFinal"] is True

            # Configure pre-existing text box content
            ws.send_json({"type": "configure", "sourceText": "Dispatch technician to Loft 31."})
            cfg = ws.receive_json()
            assert cfg["type"] == "configured"

            # Stream 0x01 PCM 16kHz audio bytes (accumulated because saveAudio=true)
            ws.send_bytes(b"\x01" + (b"\x00\x00" * 320))
            ws.send_json({"type": "audio_stream_end"})
            assert ws.receive_json()["type"] == "turn_flushed"

            # Simulate spoken self-correcting dictation turn
            ws.send_json(
                {
                    "type": "text_sim",
                    "text": "add uh wait no not Monday, Saturday at 16:00 with haustechnik kowalczyk",
                }
            )
            interim = ws.receive_json()
            assert interim["type"] == "interim"
            final = ws.receive_json()
            assert final["type"] == "final"
            assert final["replaceBuffer"] is True
            assert "Haustechnik Kowalczyk" in final["text"]

            # Commit -> saves accumulated PCM as WAV and returns final polished text
            ws.send_json({"type": "commit"})
            committed = ws.receive_json()
            assert committed["type"] == "committed"
            assert committed["audioSaved"] is True
            assert committed["audioUrl"].startswith("/api/v1/uploads/audio/")
            r_wav = client.get(committed["audioUrl"])
            assert r_wav.status_code == 200
            assert r_wav.content[:4] == b"RIFF"
