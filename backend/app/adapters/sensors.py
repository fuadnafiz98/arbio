"""Mock apartment sensor adapter over ``unit_sensors``.

Covers smoke detectors, water leak/humidity sensors, Wi-Fi routers, window/door contacts,
and occupancy/noise sensors so pre-arrival and post-departure sweeps inspect every device
in a flat uniformly.
"""

from datetime import datetime
from typing import Any

from app.db.models import unit_sensors
from app.db.session import Row, Tx

LOW_BATTERY = 20
HIGH_HUMIDITY_PCT = 78


async def for_unit(tx: Tx, unit_id: str) -> list[Row]:
    return await tx.all(
        tx.select(unit_sensors, unit_sensors.c.unit_id == unit_id).order_by(
            unit_sensors.c.resource_id
        )
    )


def describe(sensor: Row) -> dict[str, Any]:
    return {
        "sensor_id": sensor["resource_id"],
        "unit_id": sensor["unit_id"],
        "name": sensor["name"],
        "kind": sensor["kind"],
        "provider": sensor["provider"],
        "status": sensor["status"],
        "battery": sensor["battery"],
        "reading": dict(sensor["reading"] or {}),
        "last_seen_at": sensor["last_seen_at"].isoformat() if sensor["last_seen_at"] else None,
    }


async def is_unit_occupied(tx: Tx, unit_id: str) -> bool | None:
    """Return True/False if the unit has an online occupancy sensor, else None."""
    rows = await tx.all(
        tx.select(
            unit_sensors,
            unit_sensors.c.unit_id == unit_id,
            unit_sensors.c.kind == "occupancy",
        ).order_by(unit_sensors.c.resource_id)
    )
    online = [r for r in rows if (r["status"] or "").lower() != "offline"]
    if not online:
        return None
    return any(bool((r["reading"] or {}).get("occupied")) for r in online)


async def update_sensor(
    tx: Tx,
    sensor_id: str,
    *,
    now: datetime,
    status: str | None = None,
    battery: int | None = None,
    reading: dict[str, Any] | None = None,
) -> Row | None:
    row = await tx.get(unit_sensors, sensor_id)
    if row is None:
        return None
    values: dict[str, Any] = {"last_seen_at": now}
    if status is not None:
        values["status"] = status
    if battery is not None:
        values["battery"] = battery
    if reading is not None:
        merged = dict(row["reading"] or {})
        merged.update(reading)
        values["reading"] = merged
    return await tx.set(unit_sensors, sensor_id, **values)
