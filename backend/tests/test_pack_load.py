import json
import re
from pathlib import Path

import pytest
import sqlalchemy as sa

from app.db.models import credentials, facts, tickets
from app.ingest import credentials as vault_store

pytestmark = pytest.mark.anyio
PACK = Path(__file__).resolve().parents[2] / "arbio-bbh-2026" / "data"


def known_values() -> set[str]:
    locks = json.loads((PACK / "smart_locks.json").read_text())
    units = json.loads((PACK / "units.json").read_text())
    values = {c["code"] for c in locks["accessCodes"]}
    values |= {u["profile"]["wifiDetails"]["password"] for u in units}
    # Codes that appear only in prose: key boxes, building doors, pickup lockers, old wifi.
    return values | {
        "1937",
        "2580",
        "8852",
        "3307",
        "4471",
        "8124",
        "25582",
        "95881",
        "50011",
        "Neukoelln2020",
    }


async def test_no_known_code_left_in_any_text_column(app_client):
    _, services = app_client
    values = known_values()
    async with services.db.tx() as tx:
        cols = await tx.all(
            sa.text(
                "select table_name, column_name from information_schema.columns where "
                "table_schema = 'public' and data_type in ('text', 'jsonb') and "
                "table_name not in ('credentials', 'alembic_version', 'llm_cache')"
            )
        )
        leaks = []
        for c in cols:
            col, table = c["column_name"], c["table_name"]
            rows = await tx.scalars(
                sa.text(f'select "{col}"::text from "{table}" where "{col}" is not null')
            )
            for text in rows:
                leaks += [
                    (c["table_name"], c["column_name"], v)
                    for v in values
                    if re.search(r"(?<![\w])" + re.escape(v) + r"(?![\w])", text)
                ]
    assert leaks == []


async def test_conflicts_open_jobs_and_vault(app_client):
    _, services = app_client
    async with services.db.tx() as tx:
        conflicting = {
            (r["subject"], r["attribute"])
            for r in await tx.all(tx.select(facts, facts.c.status == "conflicting"))
        }
        assert ("unt-04d1cfc2733a", "backup_key_code") in conflicting  # 1937 vs 2580
        assert ("unt-467bd4d4d64f", "router") in conflicting  # Vodafone Station vs FRITZ!Box
        keyed = await tx.count(tickets, tickets.c.goal_key.isnot(None))
        assert keyed == 37
        washer = await tx.first(tx.select(tickets, tickets.c.pack_job_id == 31143390))
        assert washer["goal_key"] == "unit:kanalblick-loft:washing_machine:repair"
        assert washer["status"] == "blocked"
        # The building code changes on 1 December: both values confirmed in their windows.
        handle = "{{cred:prp-2907a8a99479:building_code}}"
        from datetime import datetime

        nov = await vault_store.reveal(
            tx, services.vault, handle, datetime.fromisoformat("2026-11-28T10:00:00+01:00")
        )
        dec = await vault_store.reveal(
            tx, services.vault, handle, datetime.fromisoformat("2026-12-01T19:30:00+01:00")
        )
        assert (nov, dec) == ("4471", "8124")
        backup = await vault_store.reveal(
            tx,
            services.vault,
            "{{cred:unt-04d1cfc2733a:backup_key}}",
            datetime.fromisoformat("2026-11-28T23:50:00+01:00"),
        )
        assert backup is None  # conflicting values are never revealed
        assert await tx.count(credentials) > 0
