"""Mock smart-climate adapter over ``climate_devices`` (the weather check's actuator).

A device has a mode (heat, cool, eco, off), a setpoint, and the flat's temperature at
the last change. While it heats, the flat warms at ``rate_c_per_h`` until the setpoint:
floor heating and storage heaters are slow, an AC unit is fast. That is what lets the
agent see whether a flat will be warm by check-in, and start early enough.

A program with a start in the future is stored in ``scheduled`` and takes over when its
time comes; reading a device settles it first, so every reader sees the same state.
"""

from datetime import datetime, timedelta
from typing import Any

from app.db.models import climate_devices
from app.db.session import Row, Tx

MODES = ("heat", "cool", "eco", "off")
# Allowed setpoints per mode, in °C. A guest can still change the thermostat themselves.
RANGES = {"heat": (16.0, 23.0), "cool": (22.0, 27.0), "eco": (12.0, 18.0)}
COMFORT_C = 21.0
COOL_C = 24.0


def _hours(a: datetime, b: datetime) -> float:
    return max((b - a).total_seconds() / 3600, 0.0)


def temperature_at(device: Row | dict[str, Any], at: datetime) -> float | None:
    """The flat's temperature at ``at``, from the last change and the running mode."""
    base = device["current_c"]
    if base is None:
        return None
    since = device["changed_at"] or at
    setpoint = device["setpoint_c"]
    rate = device["rate_c_per_h"] or 1.5
    if device["mode"] == "heat" and setpoint is not None and setpoint > base:
        return round(min(setpoint, base + rate * _hours(since, at)), 1)
    if device["mode"] == "cool" and setpoint is not None and setpoint < base:
        return round(max(setpoint, base - rate * _hours(since, at)), 1)
    return round(base, 1)


def ready_at(device: Row | dict[str, Any], target: float, start: datetime) -> datetime:
    """When the flat reaches ``target`` if the device heats (or cools) from ``start``."""
    now_temp = temperature_at(device, start)
    if now_temp is None:
        return start
    rate = device["rate_c_per_h"] or 1.5
    gap = abs(target - now_temp)
    return start + timedelta(hours=gap / rate)


async def settle(tx: Tx, device: Row, now: datetime) -> Row:
    """Apply a scheduled program whose time has come, keeping the temperature continuous."""
    plan = device["scheduled"]
    if not plan:
        return device
    start = datetime.fromisoformat(plan["start_at"])
    if start > now:
        return device
    temp = temperature_at(device, start)
    row = await tx.set(
        climate_devices,
        device["resource_id"],
        mode=plan["mode"],
        setpoint_c=plan.get("setpoint_c"),
        current_c=temp,
        changed_at=start,
        scheduled=None,
        last_seen_at=now,
    )
    assert row is not None
    return row


async def for_unit(tx: Tx, unit_id: str, now: datetime) -> list[Row]:
    rows = await tx.all(
        tx.select(climate_devices, climate_devices.c.unit_id == unit_id).order_by(
            climate_devices.c.resource_id
        )
    )
    return [await settle(tx, r, now) for r in rows]


def describe(device: Row, now: datetime) -> dict[str, Any]:
    plan = device["scheduled"]
    return {
        "device_id": device["resource_id"],
        "name": device["name"],
        "kind": device["kind"],
        "provider": device["provider"],
        "status": device["status"],
        "capabilities": list(device["capabilities"] or []),
        "mode": device["mode"],
        "setpoint_c": device["setpoint_c"],
        "temperature_c": temperature_at(device, now),
        "warms_c_per_hour": device["rate_c_per_h"],
        "scheduled": plan,
    }


async def apply(
    tx: Tx,
    device: Row,
    *,
    mode: str,
    setpoint_c: float | None,
    start_at: datetime | None,
    now: datetime,
    by: str,
    reason: str,
) -> tuple[Row, dict[str, Any]]:
    """Set a mode now, or schedule it. Returns the new row and what undo restores."""
    device = await settle(tx, device, now)
    previous = {
        "device_id": device["resource_id"],
        "mode": device["mode"],
        "setpoint_c": device["setpoint_c"],
        "scheduled": device["scheduled"],
    }
    if start_at is not None and start_at > now:
        row = await tx.set(
            climate_devices,
            device["resource_id"],
            scheduled={
                "mode": mode,
                "setpoint_c": setpoint_c,
                "start_at": start_at.isoformat(),
                "reason": reason,
                "by": by,
            },
            last_seen_at=now,
        )
    else:
        row = await tx.set(
            climate_devices,
            device["resource_id"],
            mode=mode,
            setpoint_c=setpoint_c,
            current_c=temperature_at(device, now),
            changed_at=now,
            scheduled=None,
            last_seen_at=now,
        )
    assert row is not None
    return row, previous


async def restore(tx: Tx, previous: dict[str, Any], now: datetime) -> None:
    """Undo: put the device back as it was (the temperature reached so far stays)."""
    device = await tx.get(climate_devices, previous["device_id"])
    if device is None:
        return
    await tx.set(
        climate_devices,
        device["resource_id"],
        mode=previous["mode"],
        setpoint_c=previous["setpoint_c"],
        scheduled=previous["scheduled"],
        current_c=temperature_at(device, now),
        changed_at=now,
    )
