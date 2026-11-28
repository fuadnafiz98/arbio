from unittest.mock import AsyncMock, MagicMock
from uuid import UUID

import httpx
import pytest
from asyncpg import InvalidPasswordError
from sqlalchemy import create_engine

from app import main, tracing
from app.health import clickhouse_ready, queue_depth
from app.settings import Settings


@pytest.fixture
def configured(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://demo:local@postgres/arbio")
    monkeypatch.setenv("CLICKHOUSE_URL", "http://arbio:local@clickhouse:8123")
    monkeypatch.setenv("ORGANISATION_ID", "00000000-0000-4000-8000-000000000001")
    monkeypatch.setenv("SIM_MODE", "true")
    monkeypatch.setenv("LANGFUSE_TRACING_ENABLED", "false")
    monkeypatch.setenv("RUN_BACKGROUND", "false")
    monkeypatch.setenv("CLICKHOUSE_ENABLED", "true")


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("depth", "analytics", "enabled", "code"),
    [
        (3, True, True, 200),
        (0, True, True, 200),
        (None, True, True, 503),
        (0, False, True, 503),
        (0, False, False, 200),
    ],
)
async def test_health_contract(configured, monkeypatch, depth, analytics, enabled, code):
    monkeypatch.setenv("CLICKHOUSE_ENABLED", str(enabled))
    monkeypatch.setenv("LANGFUSE_TRACING_ENABLED", "true")
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "test-public")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "test-secret")
    sdk = MagicMock()
    monkeypatch.setattr(tracing, "Langfuse", sdk)
    monkeypatch.setattr(main, "_restore_clock", AsyncMock())
    db_probe = AsyncMock(return_value=depth)
    monkeypatch.setattr(main, "queue_depth", db_probe)
    wait_probe = AsyncMock(return_value=1.5 if depth else 0.0)
    monkeypatch.setattr(main, "oldest_event_wait", wait_probe)
    clickhouse_probe = AsyncMock(return_value=analytics)
    monkeypatch.setattr(main, "clickhouse_ready", clickhouse_probe)
    clickhouse = ("ok" if analytics else "unavailable") if enabled else "disabled"
    async with (
        main.app.router.lifespan_context(main.app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=main.app), base_url="http://test"
        ) as client,
    ):
        for path in ("/api/v1/health", "/health"):
            result = await client.get(path)
            assert result.status_code == code
            assert result.json() == {
                "status": "ok" if code == 200 else "degraded",
                "db": "unavailable" if depth is None else "ok",
                "clickhouse": clickhouse,
                "clock_mode": "simulated",
                "queue_depth": depth,
                "oldest_event_wait_seconds": None if depth is None else (1.5 if depth > 0 else 0.0),
                "workers": {"live": 3, "background": 1},
                "llm_cache_mode": "record",
                "ports": {"auth": "stub", "permission": "stub", "notification": "stub"},
            }
    assert db_probe.await_args.args[1] == Settings().organisation_id
    assert clickhouse_probe.await_count == (2 if enabled else 0)
    client = sdk.return_value
    client.start_observation.assert_called_once_with(name="service.health")
    span = client.start_observation.return_value
    span.update.assert_called_once_with(
        output={
            "status": "ok" if code == 200 else "degraded",
            "db": "ok" if depth is not None else "unavailable",
            "clickhouse": clickhouse,
            "queue_depth": depth,
        }
    )
    span.end.assert_called_once_with()
    client.shutdown.assert_called_once_with()


@pytest.mark.anyio
async def test_queue_probe_filters_organisation_and_status(configured):
    organisation_id = Settings().organisation_id
    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        conn.exec_driver_sql("CREATE TABLE events (organisation_id TEXT, status TEXT)")
        conn.exec_driver_sql(
            "INSERT INTO events VALUES (?, ?)",
            [
                (organisation_id.hex, "queued"),
                (organisation_id.hex, "done"),
                (UUID(int=2).hex, "queued"),
            ],
        )
        # Run the probe's SQL on SQLite. Only the async connection interface is adapted.
        db = MagicMock()
        db.connect.return_value.__aenter__.return_value.execute = AsyncMock(
            side_effect=conn.execute
        )
        assert await queue_depth(db, organisation_id) == 1
        db.connect.return_value.__aenter__.side_effect = InvalidPasswordError()
        assert await queue_depth(db, organisation_id) is None
    engine.dispose()


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("code", "body", "ready"), [(200, "1\n", True), (200, "proxy", False), (403, "denied", False)]
)
async def test_clickhouse_probe_executes_query(configured, code, body, ready):
    def serve(request):
        assert request.content == b"SELECT 1"
        assert "Authorization" in request.headers
        return httpx.Response(code, text=body)

    async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as client:
        assert await clickhouse_ready(client, str(Settings().clickhouse_url)) is ready
