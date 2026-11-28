from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app import tracing
from app.llm import gemini
from app.llm.router import Router
from app.llm.types import ModelOutput, Prompt, Turn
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
            "metadata": {"tier": 1, "attempt": attempt, "session_id": 14, "case_id": 23, "lane": ""},
        }
    failed.update.assert_called_once_with(level="ERROR", status_message="ValueError")
    succeeded.update.assert_called_once_with(usage_details={"input": 30, "output": 10})
    failed.end.assert_called_once_with()
    succeeded.end.assert_called_once_with()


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
