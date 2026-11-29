"""Wipe every application table so the E2E run starts from an empty database.

Runs against whatever database ``Settings`` resolves (``backend/.env``), the same one
the API server uses. Truncates every table in the SQLAlchemy metadata with
RESTART IDENTITY, so case, ticket and decision ids start at 1 again and runs are
comparable. ``alembic_version`` is not in the metadata and is kept, so the schema
stays migrated.

Usage (from backend/):  uv run --locked python scripts/e2e/reset_db.py
"""

import asyncio

from sqlalchemy.ext.asyncio import create_async_engine

from app.db.seed import reset_database_identities
from app.db.session import Database
from app.settings import Settings


async def main() -> None:
    settings = Settings()
    url = settings.async_database_url
    engine = create_async_engine(url, connect_args={"server_settings": {"timezone": "UTC"}})
    db = Database(engine, settings.organisation_id)
    try:
        count, missing = await reset_database_identities(db)
    finally:
        await db.close_activity()
        await engine.dispose()
    print(f"host={url.host} db={url.database}: truncated {count} tables")
    if missing:
        print(f"not migrated yet (make seed will create them): {', '.join(missing)}")


if __name__ == "__main__":
    asyncio.run(main())
