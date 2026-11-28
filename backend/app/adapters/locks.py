"""Mock smart-lock adapter over the pack's ``locks`` and ``access_codes`` tables.

An access window is one ``access_codes`` row per smart lock the guest passes on the way
in (the property gate, the building door, the flat). Codes stay handles here; when a
stay gets a door code for the first time, the mock "lock system" generates one and it
goes straight into the vault (``credentials``), never into any other table.
"""

import secrets
from datetime import date, datetime, time
from typing import Any
from zoneinfo import ZoneInfo

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert

from app.db.models import access_codes, credentials, locks, units
from app.db.session import Row, Tx
from app.ingest import credentials as vault_store
from app.ingest.redact import Found, make_handle

BERLIN = ZoneInfo("Europe/Berlin")
LOW_BATTERY = 20


def stay_window(
    arrival: date,
    departure: date,
    check_in: str | None = None,
    check_out: str | None = None,
) -> tuple[datetime, datetime]:
    """Arrival at check-in time (15:00) to departure at check-out time (11:00), Berlin time."""
    start = datetime.combine(arrival, time.fromisoformat(check_in or "15:00"), BERLIN)
    end = datetime.combine(departure, time.fromisoformat(check_out or "11:00"), BERLIN)
    return start, end


async def locks_for_unit(tx: Tx, unit_id: str) -> list[Row]:
    """Every smart lock on the way into the flat: its own, its building's and its property's."""
    unit = await tx.get(units, unit_id)
    if unit is None:
        return []
    scopes = [
        sa.and_(locks.c.scope_type == "building", locks.c.scope_id == unit["building_id"]),
        sa.and_(locks.c.scope_type == "property", locks.c.scope_id == unit["property_id"]),
    ]
    return await tx.all(
        tx.select(locks, sa.or_(locks.c.unit_id == unit_id, *scopes)).order_by(locks.c.name)
    )


def flag(lock: Row) -> str:
    """ok, low_battery or offline. The lock's reported status decides offline."""
    if lock["status"] and lock["status"] not in ("online", "ok"):
        return "offline"
    if lock["battery"] is not None and lock["battery"] < LOW_BATTERY:
        return "low_battery"
    return "ok"


async def _ensure_door_code(
    tx: Tx, services: Any, reservation_id: str, valid_from: datetime, valid_until: datetime
) -> str:
    handle = make_handle(reservation_id, "door_code")
    exists = await tx.count(credentials, credentials.c.handle == handle)
    if not exists:
        code = f"{secrets.randbelow(900000) + 100000}"
        await vault_store.register(
            tx,
            services.vault,
            Found(code, "door_code", handle, "reservation", reservation_id, valid_from),
            source_ref=f"lock:{reservation_id}",
            source_at=services.now(),
            valid_to=valid_until,
        )
        services.redactor.remember(code, handle)
    return handle


async def set_access_window(
    tx: Tx,
    services: Any,
    *,
    reservation_id: str,
    unit_id: str,
    valid_from: datetime,
    valid_until: datetime,
) -> list[dict[str, Any]]:
    """Codes for this stay on the flat's locks; codes on any other lock are revoked."""
    lock_rows = await locks_for_unit(tx, unit_id)
    lock_ids = [r["resource_id"] for r in lock_rows]
    await revoke(tx, reservation_id=reservation_id, keep_lock_ids=lock_ids)
    if not lock_rows:
        return []
    handle = await _ensure_door_code(tx, services, reservation_id, valid_from, valid_until)
    status = "scheduled" if valid_from > services.now() else "active"
    out = []
    for lk in lock_rows:
        rid = f"slc-{reservation_id[4:]}-{lk['resource_id'][4:]}"
        await tx.execute(
            insert(access_codes)
            .values(
                organisation_id=tx.org,
                resource_id=rid,
                lock_id=lk["resource_id"],
                reservation_id=reservation_id,
                handle=handle,
                valid_from=valid_from,
                valid_until=valid_until,
                status=status,
            )
            .on_conflict_do_update(
                index_elements=["resource_id"],
                set_={"valid_from": valid_from, "valid_until": valid_until, "status": status},
            )
        )
        out.append(
            {
                "access_code_id": rid,
                "lock_id": lk["resource_id"],
                "lock_name": lk["name"],
                "handle": handle,
                "valid_from": valid_from.isoformat(),
                "valid_until": valid_until.isoformat(),
                "status": status,
            }
        )
    return out


async def revoke(tx: Tx, *, reservation_id: str, keep_lock_ids: list[str] | None = None) -> int:
    where = [
        access_codes.c.reservation_id == reservation_id,
        access_codes.c.status != "revoked",
    ]
    if keep_lock_ids:
        where.append(access_codes.c.lock_id.notin_(keep_lock_ids))
    result = await tx.execute(tx.update(access_codes, *where).values(status="revoked"))
    return result.rowcount or 0


async def remote_unlock(tx: Tx, lock: Row, now: datetime) -> Row | None:
    """Open an online demo lock with adequate battery."""
    if lock["status"] not in ("online", "ok") or (
        lock["battery"] is not None and lock["battery"] <= 10
    ):
        return None
    return await tx.set(locks, lock["resource_id"], lock_state="unlocked", last_seen_at=now)
