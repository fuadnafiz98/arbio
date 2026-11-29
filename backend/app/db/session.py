"""Organisation-scoped access to Postgres.

Every engine module talks to the database through ``Tx``. Its helpers add the
``organisation_id`` filter to selects, updates and deletes and stamp it on inserts,
so no query can forget it (plan section 5).
"""

import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable, Callable, Iterable, Mapping, Sequence
from contextlib import asynccontextmanager
from contextvars import ContextVar
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.engine import RowMapping
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine

Row = RowMapping
ENGINE_ACTIVITY_LOCK = 0x41524249  # "ARBI", scoped to this PostgreSQL database
log = logging.getLogger(__name__)


async def retry_deadlock[T](operation: Callable[[], Awaitable[T]]) -> T:
    """Retry a rolled-back PostgreSQL deadlock at an idempotent operation boundary."""
    for delay in (0.01, 0.03):
        try:
            return await operation()
        except DBAPIError as exc:
            if getattr(exc.orig, "sqlstate", None) != "40P01":
                raise
            log.warning(
                "PostgreSQL deadlock rolled back, retrying %s",
                getattr(operation, "__name__", type(operation).__name__),
            )
            await asyncio.sleep(delay)
    return await operation()


class Tx:
    def __init__(self, conn: AsyncConnection, org: UUID):
        self.conn = conn
        self.org = org
        self._after_commit: list[Callable[[], Any]] = []

    def after_commit(self, callback: Callable[[], Any]) -> None:
        self._after_commit.append(callback)

    # -- statement builders ---------------------------------------------------------

    def _scoped(self, table: sa.Table) -> sa.ColumnElement[bool]:
        return table.c.organisation_id == self.org

    def select(self, table: sa.Table, *where: Any) -> sa.Select:
        return sa.select(table).where(self._scoped(table), *where)

    def select_cols(self, table: sa.Table, *cols: Any) -> sa.Select:
        return sa.select(*cols).where(self._scoped(table))

    def update(self, table: sa.Table, *where: Any) -> sa.Update:
        return sa.update(table).where(self._scoped(table), *where)

    def delete(self, table: sa.Table, *where: Any) -> sa.Delete:
        return sa.delete(table).where(self._scoped(table), *where)

    # -- execution ----------------------------------------------------------------------

    async def execute(self, stmt: Any, params: Any = None) -> sa.CursorResult:
        return await self.conn.execute(stmt, params) if params else await self.conn.execute(stmt)

    async def all(self, stmt: Any) -> list[Row]:
        return list((await self.conn.execute(stmt)).mappings().all())

    async def first(self, stmt: Any) -> Row | None:
        return (await self.conn.execute(stmt)).mappings().first()

    async def one(self, stmt: Any) -> Row:
        return (await self.conn.execute(stmt)).mappings().one()

    async def scalar(self, stmt: Any) -> Any:
        return (await self.conn.execute(stmt)).scalar()

    async def scalars(self, stmt: Any) -> list[Any]:
        return list((await self.conn.execute(stmt)).scalars().all())

    # -- convenience ------------------------------------------------------------------------

    async def get(self, table: sa.Table, key: Any, column: str | None = None) -> Row | None:
        col = table.c[column] if column else _primary(table)
        return await self.first(self.select(table, col == key))

    async def insert(self, table: sa.Table, values: Mapping[str, Any]) -> Row:
        row = {**values, "organisation_id": self.org}
        return await self.one(sa.insert(table).values(row).returning(table))

    async def insert_many(self, table: sa.Table, rows: Iterable[Mapping[str, Any]]) -> int:
        batch = [{**row, "organisation_id": self.org} for row in rows]
        if not batch:
            return 0
        await self.conn.execute(sa.insert(table), batch)
        return len(batch)

    async def set(self, table: sa.Table, key: Any, **values: Any) -> Row | None:
        stmt = self.update(table, _primary(table) == key).values(**values).returning(table)
        return await self.first(stmt)

    async def count(self, table: sa.Table, *where: Any) -> int:
        stmt = sa.select(sa.func.count()).select_from(table).where(self._scoped(table), *where)
        return int(await self.scalar(stmt) or 0)


def _primary(table: sa.Table) -> sa.Column:
    keys = [c for c in table.primary_key.columns if c.name != "organisation_id"]
    return keys[0] if keys else table.c.organisation_id


class Database:
    def __init__(self, engine: AsyncEngine, organisation_id: UUID):
        self.engine = engine
        self.org = organisation_id
        # Waiting for maintenance must not occupy connections needed by active turns.
        self._activity_engine = create_async_engine(engine.url, pool_pre_ping=True)
        self._activity_mode: ContextVar[bool | None] = ContextVar("engine_activity", default=None)

    async def close_activity(self) -> None:
        await self._activity_engine.dispose()

    @asynccontextmanager
    async def activity(self, *, exclusive: bool = False) -> AsyncIterator[None]:
        """Let active turns finish before a seed/reset can replace their database rows."""
        current = self._activity_mode.get()
        if current is not None:
            if exclusive and not current:
                raise RuntimeError("Cannot reset the engine during a shared operation")
            yield
            return
        lock = sa.func.pg_advisory_xact_lock if exclusive else sa.func.pg_advisory_xact_lock_shared
        async with self._activity_engine.begin() as conn:
            await conn.execute(sa.select(lock(ENGINE_ACTIVITY_LOCK, 1)))
            token = self._activity_mode.set(exclusive)
            try:
                yield
            finally:
                self._activity_mode.reset(token)

    @asynccontextmanager
    async def tx(self) -> AsyncIterator[Tx]:
        async with self.engine.begin() as conn:
            tx = Tx(conn, self.org)
            yield tx
        for callback in tx._after_commit:
            callback()

    async def read(self, stmt_builder: Any) -> Any:
        async with self.tx() as tx:
            return await stmt_builder(tx)


def as_dict(row: Row | Mapping[str, Any] | None) -> dict[str, Any] | None:
    return dict(row) if row is not None else None


def as_dicts(rows: Sequence[Row]) -> list[dict[str, Any]]:
    return [dict(r) for r in rows]
