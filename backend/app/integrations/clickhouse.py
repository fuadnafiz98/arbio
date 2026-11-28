"""The five ClickHouse log tables, written in batches (plan section 6).

Rows go to an in-memory buffer and are flushed with ``INSERT ... FORMAT JSONEachRow``
over ClickHouse's HTTP interface. If ClickHouse is unreachable the buffer is kept,
bounded, and the metrics endpoint falls back to Postgres. No sort key is nullable;
``case_id`` is 0 where there is no case.
"""

import json
import logging
from collections import defaultdict, deque
from datetime import UTC, datetime
from typing import Any

import httpx

log = logging.getLogger(__name__)

DDL = {
    "event_log": """
        CREATE TABLE IF NOT EXISTS event_log (
            organisation_id String, at DateTime64(3, 'UTC'), event_id UInt64, kind String,
            source String, case_id UInt64, status String, summary String
        ) ENGINE = MergeTree ORDER BY (organisation_id, at, event_id)""",
    "decision_log": """
        CREATE TABLE IF NOT EXISTS decision_log (
            session_id UInt64, at DateTime64(3, 'UTC'), decision_id UInt64, case_id UInt64,
            tool String, lane String, rule_ids Array(UInt64), level String, verdict String,
            decided String, policy_version String, actor String
        ) ENGINE = MergeTree ORDER BY (session_id, at)""",
    "llm_calls": """
        CREATE TABLE IF NOT EXISTS llm_calls (
            session_id UInt64, case_id UInt64, at DateTime64(3, 'UTC'), tier UInt8, model String,
            seed Int32, lane String, purpose String, tokens_in UInt32, tokens_out UInt32,
            latency_ms UInt32, cache_hit UInt8, retries UInt8
        ) ENGINE = MergeTree ORDER BY (session_id, at)""",
    "task_runs_log": """
        CREATE TABLE IF NOT EXISTS task_runs_log (
            task_id UInt64, ran_at DateTime64(3, 'UTC'), handler String, outcome String,
            events_emitted UInt32, findings UInt32
        ) ENGINE = MergeTree ORDER BY (task_id, ran_at)""",
    "reply_log": """
        CREATE TABLE IF NOT EXISTS reply_log (
            case_id UInt64, at DateTime64(3, 'UTC'), draft_id UInt64, audience String,
            language String, critic_score Float32, checks_failed UInt8, staff_edited UInt8,
            guest_reasked UInt8, sent_by String
        ) ENGINE = MergeTree ORDER BY (case_id, at)""",
}
MAX_BUFFER = 20_000


_STRING_COLUMNS = {
    "organisation_id",
    "kind",
    "source",
    "status",
    "summary",
    "tool",
    "lane",
    "level",
    "verdict",
    "decided",
    "policy_version",
    "actor",
    "model",
    "purpose",
    "handler",
    "outcome",
    "audience",
    "language",
    "sent_by",
}


def _value(v: Any, key: str = "") -> Any:
    if isinstance(v, datetime):
        return v.astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
    if v is None:
        return "" if key in _STRING_COLUMNS else 0
    return v


class Analytics:
    def __init__(self, settings: Any, http: httpx.AsyncClient):
        self.url = str(settings.clickhouse_url) if settings.clickhouse_url else ""
        self.enabled = settings.clickhouse_enabled and settings.clickhouse_url is not None
        self.http = http
        self.buffer: dict[str, deque] = defaultdict(lambda: deque(maxlen=MAX_BUFFER))
        self.ready = False
        # Everything logged, kept in memory too, so tests and the credential check can read it.
        self.history: dict[str, deque] = defaultdict(lambda: deque(maxlen=MAX_BUFFER))

    def log(self, table: str, row: dict[str, Any]) -> None:
        clean = {k: _value(v, k) for k, v in row.items()}
        self.buffer[table].append(clean)
        self.history[table].append(clean)

    async def _post(self, query: str, body: str | None = None) -> httpx.Response:
        url = httpx.URL(self.url).copy_merge_params({"query": query})
        return await self.http.post(url, content=body.encode() if body else None, timeout=5)

    async def ensure_tables(self) -> bool:
        if not self.enabled:
            return False
        try:
            for ddl in DDL.values():
                r = await self._post(" ".join(ddl.split()))
                r.raise_for_status()
            self.ready = True
        except (httpx.HTTPError, OSError) as exc:
            log.warning("ClickHouse tables not created: %s", type(exc).__name__)
            self.ready = False
        return self.ready

    async def flush(self) -> int:
        if not self.enabled:
            self.buffer.clear()
            return 0
        if not self.ready and not await self.ensure_tables():
            return 0
        written = 0
        for table, rows in list(self.buffer.items()):
            if not rows:
                continue
            batch = list(rows)
            body = "\n".join(json.dumps(r, default=str) for r in batch)
            try:
                r = await self._post(f"INSERT INTO {table} FORMAT JSONEachRow", body)
                r.raise_for_status()
            except (httpx.HTTPError, OSError) as exc:
                log.warning("ClickHouse insert into %s failed: %s", table, type(exc).__name__)
                self.ready = False
                return written
            for _ in batch:
                rows.popleft()
            written += len(batch)
        return written

    async def query(self, sql: str) -> list[dict[str, Any]] | None:
        if not self.enabled:
            return None
        await self.flush()
        try:
            r = await self._post(sql + " FORMAT JSON")
            r.raise_for_status()
            return r.json().get("data", [])
        except (httpx.HTTPError, OSError, ValueError):
            return None

    async def truncate(self) -> None:
        self.buffer.clear()
        self.history.clear()
        if not self.ready:
            return
        for table in DDL:
            try:
                await self._post(f"TRUNCATE TABLE IF EXISTS {table}")
            except (httpx.HTTPError, OSError):
                return
