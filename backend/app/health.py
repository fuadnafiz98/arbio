import asyncio
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

import httpx
import sqlalchemy as sa
from asyncpg import PostgresError
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncEngine

from app.db.models import events

PROBE_TIMEOUT = 2.0
ClickHouseStatus = Literal["ok", "unavailable", "disabled"]


class PortModes(BaseModel):
    auth: Literal["stub", "http"] = "stub"
    permission: Literal["stub", "http"] = "stub"
    notification: Literal["stub", "http"] = "stub"


class WorkerCounts(BaseModel):
    live: int = 3
    background: int = 1


class Health(BaseModel):
    status: Literal["ok", "degraded"]
    db: Literal["ok", "unavailable"]
    clickhouse: ClickHouseStatus
    queue_depth: int | None
    oldest_event_wait_seconds: float | None = None
    workers: WorkerCounts = WorkerCounts()
    clock_mode: Literal["real", "simulated"]
    llm_cache_mode: Literal["off", "record", "replay"] = "record"
    ports: PortModes


async def queue_depth(engine: AsyncEngine, organisation_id: UUID) -> int | None:
    count = (
        sa.select(sa.func.count())
        .select_from(events)
        .where(
            events.c.organisation_id == organisation_id,
            events.c.status == "queued",
        )
    )
    try:
        async with asyncio.timeout(PROBE_TIMEOUT), engine.connect() as connection:
            return (await connection.execute(count)).scalar_one()
    except (OSError, PostgresError, sa.exc.SQLAlchemyError):
        return None


async def oldest_event_wait(
    engine: AsyncEngine, organisation_id: UUID, now: datetime | None = None
) -> float | None:
    stmt = (
        sa.select(sa.func.min(events.c.at))
        .select_from(events)
        .where(
            events.c.organisation_id == organisation_id,
            events.c.status == "queued",
        )
    )
    try:
        async with asyncio.timeout(PROBE_TIMEOUT), engine.connect() as connection:
            oldest = (await connection.execute(stmt)).scalar_one_or_none()
    except (OSError, PostgresError, sa.exc.SQLAlchemyError):
        return None
    if oldest is None:
        return 0.0
    ref = now or datetime.now(UTC)
    if oldest.tzinfo is None:
        oldest = oldest.replace(tzinfo=UTC)
    return max(0.0, round((ref - oldest).total_seconds(), 2))


async def clickhouse_ready(client: httpx.AsyncClient, url: str) -> bool:
    try:
        async with asyncio.timeout(PROBE_TIMEOUT):
            response = await client.post(url, content="SELECT 1")
            return response.status_code == 200 and response.text.strip() == "1"
    except (TimeoutError, httpx.RequestError):
        return False
