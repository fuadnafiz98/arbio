"""Shared fixtures: a migrated test database, the pack loaded fresh, and persona headers.

Tests need PostgreSQL. ``TEST_DATABASE_URL`` names the database (it is created if
missing); the default is the local development container on port 55432.
"""

import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path

import httpx
import pytest

BACKEND = Path(__file__).resolve().parents[1]
DEFAULT_DB = "postgresql://arbio:arbio_local@127.0.0.1:55432/arbio_test"
TEST_ENV = {
    "SIM_MODE": "true",
    "RUN_BACKGROUND": "false",
    "CLICKHOUSE_ENABLED": "false",
    "LLM_ENABLED": "false",
    "LANGFUSE_TRACING_ENABLED": "false",
    "AUTH_MODE": "dev",
}


def _test_db_url() -> str:
    return os.environ.get("TEST_DATABASE_URL", DEFAULT_DB)


async def _create_database(url: str) -> None:
    import asyncpg

    base, name = url.rsplit("/", 1)
    conn = await asyncpg.connect(base + "/postgres")
    try:
        exists = await conn.fetchval("select 1 from pg_database where datname = $1", name)
        if not exists:
            await conn.execute(f'create database "{name}"')
    finally:
        await conn.close()


@pytest.fixture(scope="session")
def migrated_db() -> str:
    url = _test_db_url()
    try:
        asyncio.run(_create_database(url))
    except OSError as exc:
        pytest.skip(f"PostgreSQL not reachable for tests: {exc}")
    env = {**os.environ, "DATABASE_URL": url}
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=BACKEND,
        env=env,
        check=True,
        capture_output=True,
    )
    return url


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def engine_env(migrated_db, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", migrated_db)
    for key, value in TEST_ENV.items():
        monkeypatch.setenv(key, value)
    return migrated_db


@pytest.fixture
async def app_client(engine_env):
    """(client, services) over the real app, with the pack loaded fresh."""
    from app.main import app
    from app.replay.pack_loader import load_pack

    async with app.router.lifespan_context(app):
        services = app.state.services
        await load_pack(services)
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            yield client, services


def actor(role: str, sub: str = "test-user", **claims) -> dict[str, str]:
    """The X-Dev-Actor header for a persona."""
    return {"X-Dev-Actor": json.dumps({"role": role, "sub": sub, **claims})}


ADMIN_GC = actor(
    "admin", "80204b2637f39f058f9823c3", name="Lena Hartmann", team="guest_comm_de_at", step_up=True
)
ADMIN_PM = actor(
    "admin",
    "8f743b3dd2a2a18bd68c8663",
    name="Jonas Albrecht",
    team="property_management_de",
    step_up=True,
)
ADMIN_GX = actor(
    "admin", "326e4d325e96b1ed479694dd", name="Priya Menon", team="guest_experience", step_up=True
)
ADMIN_OPS = actor(
    "admin", "b98583a0916569eacd8924b7", name="Felix Brandt", team="central_ops", step_up=True
)
SERVICE = actor("service", "replay")


@pytest.fixture(scope="module")
def module_env(migrated_db):
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("DATABASE_URL", migrated_db)
        for key, value in TEST_ENV.items():
            mp.setenv(key, value)
        yield mp


async def start_replay(branch: dict | None = None):
    """Enter the app's lifespan and load the pack with the startup sweep."""
    from app.main import app
    from app.replay import sim

    ctx = app.router.lifespan_context(app)
    await ctx.__aenter__()
    services = app.state.services
    await sim.load(services, branch=branch or {})
    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
    return ctx, client, services


async def stop_replay(ctx, client) -> None:
    await client.aclose()
    await ctx.__aexit__(None, None, None)


def at(text: str):
    from datetime import datetime

    return datetime.fromisoformat(text)
