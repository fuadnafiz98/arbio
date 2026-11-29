"""The model path, the voice socket and the live stream.

No Gemini key is available in tests, so the provider call is replaced by a scripted
response; everything around it (prompt assembly, validation, the gate, caching, the
llm_calls log) is the real code.
"""

import pytest
from pydantic import SecretStr
from starlette.testclient import TestClient

from app.db.models import cases, llm_cache, messages, session_messages
from app.events.worker import drain
from app.llm import gemini
from app.llm.types import ModelOutput, ToolCall
from tests.conftest import actor

pytestmark = pytest.mark.anyio
SARAH = "rsv-03585cf0370c"


async def test_the_harness_runs_a_models_tool_calls_through_the_gate(app_client, monkeypatch):
    client, services = app_client
    monkeypatch.setattr(services.settings, "llm_enabled", True)
    services.settings.gemini_api_key = SecretStr("test-key")
    services.settings.llm_tier1_model = "gemini-tier-1"
    services.settings.llm_tier2_model = "gemini-tier-2"
    prompts = []

    async def scripted(api_key, model, tier, prompt, tools, schema, *, force_tool, seed, **_):
        prompts.append((model, prompt, tools, schema))
        if schema is not None:  # the split step
            data = schema.model_validate(
                {
                    "language": "en",
                    "flags": [],
                    "needs": [{"summary": "Cold shower", "situation_type": "building_outage"}],
                }
            )
            return ModelOutput(
                text=data.model_dump_json(),
                tool_calls=[],
                model=model,
                tier=tier,
                tokens_in=50,
                tokens_out=20,
                data=data,
            )
        if not any(t.role == "tool" for t in prompt.turns):
            brief = {
                "points": [
                    {"key": "ack", "text_en": "Thanks"},
                    {
                        "key": "custom",
                        "params": {"text": "We are on it."},
                        "text_en": "We are on it.",
                    },
                ]
            }
            return ModelOutput(
                text=None,
                tool_calls=[ToolCall("message_guest", {"brief": brief})],
                model=model,
                tier=tier,
                tokens_in=900,
                tokens_out=60,
                raw={"candidates": []},
            )
        return ModelOutput(
            text="Done.", tool_calls=[], model=model, tier=tier, tokens_in=950, tokens_out=5
        )

    monkeypatch.setattr(gemini, "generate", scripted)
    headers = actor("guest", "g", reservation_ids=[SARAH])
    r = await client.post(
        "/api/v1/guest/messages", json={"text": "The shower is ice cold"}, headers=headers
    )
    assert r.status_code == 202
    await drain(services)
    async with services.db.tx() as tx:
        case = await tx.first(tx.select(cases, cases.c.reservation_id == SARAH))
        sent = await tx.all(
            tx.select(messages, messages.c.case_id == case["id"], messages.c.direction == "out")
        )
        steps = await tx.all(
            tx.select(session_messages).where(session_messages.c.model == "gemini-tier-2")
        )
        cached = await tx.count(llm_cache)
    assert sent, "the model's message_guest call did not send"
    assert steps and cached >= 2
    model, prompt, tools, _ = next(p for p in prompts if p[3] is None and p[0] == "gemini-tier-2")
    assert any(t.text and "<guest_message>" in t.text for t in prompt.turns)  # delimited data
    assert {"message_guest", "finish_turn"} <= {t.name for t in tools}
    assert "open_tickets" not in {t.name for t in tools}
    assert any(r["model"] == "gemini-tier-2" for r in services.analytics.history["llm_calls"])


def test_voice_socket_in_text_mode(engine_env, monkeypatch):
    from app.main import app

    async def mute_synthesis(services, text):
        return None

    monkeypatch.setattr("app.voice.socket.synthesize", mute_synthesis)
    monkeypatch.setenv("RUN_BACKGROUND", "true")
    with TestClient(app) as tc:
        from app.replay.pack_loader import load_pack

        tc.portal.call(load_pack, app.state.services)
        created = tc.post(
            "/api/v1/voice/sessions",
            json={"reservationId": SARAH, "callKind": "ai_voice", "initiatedBy": "guest"},
        )
        assert created.status_code == 201
        ws_url = created.json()["wsUrl"]
        with tc.websocket_connect(ws_url) as ws:
            ready = ws.receive_json()
            assert ready["type"] == "session_ready"
            ws.send_json(
                {"type": "text_input", "text": "Hi, what is the check-out time on Sunday?"}
            )
            kinds = []
            for _ in range(10):
                msg = ws.receive_json()
                kinds.append(msg["type"])
                if (
                    msg["type"] == "transcript"
                    and msg.get("speaker") == "ai"
                    and "concierge" not in msg.get("text", "").lower()
                ):
                    assert "{{cred:" not in msg["text"]
                    break
            assert "transcript" in kinds
            ws.send_json({"type": "end_call"})


async def test_stream_is_filtered_by_role(app_client):
    client, services = app_client
    from app.events.stream import Audience

    services.bus.publish(
        "message.created", 1, "for Sarah", services.now(), Audience(reservation_ids=(SARAH,))
    )
    services.bus.publish(
        "message.created",
        2,
        "for someone else",
        services.now(),
        Audience(reservation_ids=("rsv-other",)),
    )
    services.bus.publish("decision.requested", 3, "admin only", services.now(), Audience())
    guest = actor("guest", "g", reservation_ids=[SARAH])
    r = await client.get("/api/v1/engine/stream?once=true", headers=guest)
    body = r.text
    assert "for Sarah" in body and "someone else" not in body and "admin only" not in body
    r = await client.get(
        "/api/v1/engine/stream?once=true", headers=actor("admin", "a", team="guest_comm_de_at")
    )
    assert "admin only" in r.text
