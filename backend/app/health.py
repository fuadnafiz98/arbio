import asyncio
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


class Health(BaseModel):
    status: Literal["ok", "degraded"]
    db: Literal["ok", "unavailable"]
    clickhouse: ClickHouseStatus
    queue_depth: int | None
    clock_mode: Literal["real", "simulated"]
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


async def clickhouse_ready(client: httpx.AsyncClient, url: str) -> bool:
    try:
        async with asyncio.timeout(PROBE_TIMEOUT):
            response = await client.post(url, content="SELECT 1")
            return response.status_code == 200 and response.text.strip() == "1"
    except (TimeoutError, httpx.RequestError):
        return False
