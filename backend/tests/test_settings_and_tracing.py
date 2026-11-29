from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app import tracing
from app.llm import gemini
from app.llm.router import Router
from app.llm.types import ModelOutput, Prompt, ToolCall, Turn
from app.replay import situations
from app.settings import Settings


def test_pg_fields_from_dotenv_and_url_override(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text(
        "PGHOST=pg.example.test\nPGPORT=6432\nPGUSER=demo\nPGDATABASE=stays\n"
        "PGPASSWORD='a@b:c/%#d'\nPGSSLMODE=require\n"
    )
    for key in (
        "DATABASE_URL",
        "PGHOST",
        "PGPORT",
        "PGUSER",
        "PGPASSWORD",
        "PGDATABASE",
        "PGSSLMODE",
    ):
        monkeypatch.delenv(key, raising=False)
    settings = Settings(_env_file=env)
    url = settings.async_database_url
    assert (url.host, url.port, url.username, url.database) == (
        "pg.example.test",
        6432,
        "demo",
        "stays",
    )
    assert url.drivername == "postgresql+asyncpg"
    assert url.password == "a@b:c/%#d"
    assert url.password not in repr(settings)
    assert dict(url.query) == {"ssl": "require"}

    monkeypatch.setenv(
        "DATABASE_URL", "postgresql://other@db.example.test/override?sslmode=verify-full"
    )
    override = Settings(_env_file=env).async_database_url
    assert (override.host, override.database, override.query["ssl"]) == (
        "db.example.test",
        "override",
        "verify-full",
    )


@pytest.mark.parametrize(("enabled", "secret"), [(True, ""), (False, "sample-secret")])
def test_optional_tracing_creates_no_client(monkeypatch, enabled, secret):
    monkeypatch.setenv("LANGFUSE_TRACING_ENABLED", str(enabled))
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "sample-public")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", secret)
    sdk = MagicMock()
    monkeypatch.setattr(tracing, "Langfuse", sdk)
    with tracing.langfuse_client(Settings(_env_file=None)) as client:
        assert client is None
    sdk.assert_not_called()


@pytest.mark.anyio
async def test_router_traces_each_provider_attempt_with_usage_and_sanitized_errors(monkeypatch):
    settings = Settings(_env_file=None, gemini_api_key="test-key", llm_cache_mode="off")
    tracer = MagicMock()
    failed, succeeded = MagicMock(), MagicMock()
    tracer.start_observation.side_effect = [failed, succeeded]
    request = AsyncMock(
        side_effect=[
            ValueError("private guest message"),
            ModelOutput("private reply", [], settings.llm_tier1_model, 1, 30, 10),
        ]
    )
    monkeypatch.setattr(gemini, "generate", request)
    router = Router(SimpleNamespace(settings=settings, langfuse=tracer, db=None, analytics=None))

    out = await router.ask(
        1,
        Prompt(system="Answer the guest.", turns=[Turn(role="user", text="private guest message")]),
        purpose="split",
        session_id=14,
        case_id=23,
    )

    assert out.tokens_in == 30
    assert request.await_count == 2
    for attempt, call in enumerate(tracer.start_observation.call_args_list, 1):
        assert call.kwargs == {
            "name": "llm.split",
            "as_type": "generation",
            "model": settings.llm_tier1_model,
            "metadata": {
                "tier": 1,
                "attempt": attempt,
                "session_id": 14,
                "case_id": 23,
                "lane": "",
            },
            "input": [
                {"role": "system", "content": "Answer the guest."},
                {"role": "user", "content": "private guest message"},
            ],
        }
    # The provider error text stays out of the trace; the prompt is sent as input only.
    failed.update.assert_called_once_with(level="ERROR", status_message="ValueError")
    succeeded.update.assert_called_once_with(
        output="private reply", usage_details={"input": 30, "output": 10}
    )
    failed.end.assert_called_once_with()
    succeeded.end.assert_called_once_with()


@pytest.mark.anyio
async def test_a_timed_out_call_goes_a_tier_up_without_a_same_tier_retry(monkeypatch):
    settings = Settings(_env_file=None, gemini_api_key="test-key", llm_cache_mode="off")
    request = AsyncMock(
        side_effect=[
            TimeoutError(),
            ModelOutput("reply", [], settings.llm_tier2_model, 2, 5, 2),
        ]
    )
    monkeypatch.setattr(gemini, "generate", request)
    router = Router(SimpleNamespace(settings=settings, langfuse=None, db=None, analytics=None))

    out = await router.ask(1, Prompt(system="s", turns=[Turn(role="user", text="hello")]))

    assert out.model == settings.llm_tier2_model
    assert request.await_count == 2
    assert [c.args[1] for c in request.await_args_list] == [
        settings.llm_tier1_model,
        settings.llm_tier2_model,
    ]


@pytest.mark.anyio
async def test_a_timeout_on_the_top_tier_steps_down_once_within_the_deadline(monkeypatch):
    import time

    settings = Settings(_env_file=None, gemini_api_key="test-key", llm_cache_mode="off")
    request = AsyncMock(
        side_effect=[
            TimeoutError(),
            ModelOutput("reply", [], settings.llm_tier1_model, 1, 5, 2),
        ]
    )
    monkeypatch.setattr(gemini, "generate", request)
    router = Router(SimpleNamespace(settings=settings, langfuse=None, db=None, analytics=None))

    out = await router.ask(
        3,
        Prompt(system="s", turns=[Turn(role="user", text="hello")]),
        deadline=time.monotonic() + 1,
        step_down=True,
    )

    assert out.model == settings.llm_tier1_model
    assert [c.args[1] for c in request.await_args_list] == [
        settings.llm_tier3_model,
        settings.llm_tier1_model,
    ]
    # Past the deadline a call still gets the floor, not the full provider timeout.
    assert request.await_args_list[0].kwargs["max_seconds"] == settings.llm_min_call_seconds


@pytest.mark.anyio
async def test_router_omits_content_when_capture_is_off(monkeypatch):
    settings = Settings(
        _env_file=None,
        gemini_api_key="test-key",
        llm_cache_mode="off",
        langfuse_capture_content=False,
    )
    tracer = MagicMock()
    reply = ModelOutput("private reply", [], settings.llm_tier1_model, 1, 5, 2)
    monkeypatch.setattr(gemini, "generate", AsyncMock(return_value=reply))
    router = Router(SimpleNamespace(settings=settings, langfuse=tracer, db=None, analytics=None))

    await router.ask(1, Prompt(system="s", turns=[Turn(role="user", text="private guest message")]))

    assert tracer.start_observation.call_args.kwargs["input"] is None
    generation = tracer.start_observation.return_value
    generation.update.assert_called_once_with(output=None, usage_details={"input": 5, "output": 2})
    assert "private" not in str(tracer.mock_calls)


def test_prompt_view_renders_tools_and_hides_media():
    prompt = Prompt(
        system="sys",
        turns=[
            Turn(role="user", text="photo of the leak", images=[(b"x" * 2048, "image/jpeg")]),
            Turn(role="model", tool_calls=[ToolCall(name="lookup", args={"unit": 4}, id="c1")]),
            Turn(role="tool", tool_name="lookup", tool_call_id="c1", tool_result={"ok": True}),
        ],
    )
    assert tracing.prompt_view(prompt) == [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "photo of the leak\n[image/jpeg, 2.0 KB]"},
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": "c1",
                    "type": "function",
                    "function": {"name": "lookup", "arguments": {"unit": 4}},
                }
            ],
        },
        {"role": "tool", "name": "lookup", "tool_call_id": "c1", "content": {"ok": True}},
    ]
    out = ModelOutput(None, [ToolCall(name="lookup", args={}, id="c2")], "m", 1)
    assert tracing.output_view(out)["tool_calls"][0]["function"]["name"] == "lookup"


def test_replay_traces_counts_and_hides_error_inputs(tmp_path, monkeypatch):
    monkeypatch.setenv("LANGFUSE_TRACING_ENABLED", "true")
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "sample-public")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "sample-secret")
    monkeypatch.setenv("LANGFUSE_BASE_URL", "https://traces.example.test")
    sdk = MagicMock()
    monkeypatch.setattr(tracing, "Langfuse", sdk)
    pack = Path(__file__).resolve().parents[2] / "arbio-bbh-2026" / "data"
    monkeypatch.setattr("sys.argv", ["situations", str(pack), "--situation", "S04"])
    situations.main()
    sdk.assert_called_once_with(
        public_key="sample-public",
        secret_key="sample-secret",
        base_url="https://traces.example.test",
    )
    client = sdk.return_value
    client.start_observation.assert_called_once_with(name="replay.load")
    span = client.start_observation.return_value
    span.update.assert_called_once_with(output={"events": 73, "conditional": 21})
    span.end.assert_called_once_with()
    client.shutdown.assert_called_once_with()

    (tmp_path / "_meta.json").write_text('{"snapshotAt":"credential-like-input"}')
    monkeypatch.setattr("sys.argv", ["situations", str(tmp_path)])
    with pytest.raises(SystemExit):
        situations.main()
    span.update.assert_called_with(level="ERROR", status_message="ValidationError")
    assert "credential-like-input" not in str(span.mock_calls)
    assert client.shutdown.call_count == 2
