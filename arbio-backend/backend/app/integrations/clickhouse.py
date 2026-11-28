from __future__ import annotations

from typing import Any

from apps.api.deps import get_repo
from packages.config import Settings
from packages.storage.clickhouse.client import ClickHouseClient


def get_clickhouse_client(settings: Settings | None = None) -> ClickHouseClient:
    """Return the active ClickHouseClient from BatonRepository (or a new instance if custom settings given)."""
    if settings is not None:
        return ClickHouseClient(settings=settings)
    repo = get_repo()
    ch = getattr(repo, "ch", None)
    if isinstance(ch, ClickHouseClient):
        return ch
    return ClickHouseClient()


async def query_ocel_events(case_id: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
    """Query OCEL 2.0 events via ClickHouse (falling back to BatonRepository memory store)."""
    repo = get_repo()
    return await repo.query_ocel(case_id=case_id, limit=limit)


async def query_agent_traces(limit: int = 100) -> dict[str, Any]:
    """Query AI agent traces & materialized view rollups via ClickHouse/memory fallback."""
    repo = get_repo()
    return await repo.query_traces(limit=limit)


async def query_cleaning_duration_quantiles(unit_id: str | None = None) -> list[dict[str, Any]]:
    """Query housekeeping duration p50/p90 quantiles directly from ClickHouse OLAP."""
    client = get_clickhouse_client()
    return await client.query_cleaning_duration_quantiles(unit_id=unit_id)


__all__ = [
    "ClickHouseClient",
    "get_clickhouse_client",
    "query_agent_traces",
    "query_cleaning_duration_quantiles",
    "query_ocel_events",
]
