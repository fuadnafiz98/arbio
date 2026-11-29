"""Unified device & sensor health sweep across locks, climate devices, and apartment sensors.

Pure deterministic checks: zero LLM calls when a flat is healthy. Every flagged issue carries
ontology-resolved ownership (``owner_party``, ``owner_team``, optional ``building_contact``)
and a recommended operational action so the agent/rule engine routes it to the right person.
"""

from __future__ import annotations

import hashlib
from datetime import datetime
from typing import Any

from app.adapters import climate as climate_adapter
from app.adapters import locks as lock_adapter
from app.adapters import sensors as sensor_adapter
from app.db.models import access_codes, units
from app.db.session import Row, Tx
from app.ontology import ground as ontology_ground

PM_TEAM = {"Berlin": "property_management_de", "Wien": "property_management_at"}

SYSTEM_KIND_BY_CATEGORY = {
    "lock": "access",
    "climate": "heating",
    "smoke_detector": "safety",
    "leak_sensor": "plumbing",
    "wifi_router": "internet",
    "window_contact": "unit_interior",
    "occupancy": "unit_interior",
}


def _pm_team(unit: Row | dict[str, Any] | None) -> str:
    return PM_TEAM.get((unit or {}).get("city") or "", "property_management_de")


async def _ownership(
    tx: Tx, unit: Row, category: str, *, scope_type: str | None = None
) -> tuple[str, str, dict[str, Any] | None]:
    """Resolve who owns a device issue using certified ontology rows when present."""
    sys_kind = SYSTEM_KIND_BY_CATEGORY.get(category, category)
    owned = await ontology_ground.system_owner(tx, unit["resource_id"], sys_kind)
    pm_team = _pm_team(unit)
    if owned:
        party = owned.get("owner_party") or "arbio"
        contact = owned.get("contact") if party != "arbio" else None
        return party, pm_team, contact
    if scope_type in ("building", "property") and category == "lock":
        return "building_management", pm_team, None
    return "arbio", pm_team, None


def issue_fingerprint(issues: list[dict[str, Any]]) -> str:
    """Stable short fingerprint for deduplicating findings with the same set of issues."""
    parts = sorted(f"{i.get('device_id')}:{i.get('code')}" for i in issues)
    return hashlib.sha256("|".join(parts).encode()).hexdigest()[:12]


async def sweep_unit_devices(
    tx: Tx,
    unit_id: str,
    *,
    phase: str = "inspect",  # pre_arrival | post_departure | inspect
    reservation: Row | None = None,
    now: datetime,
) -> dict[str, Any]:
    """Inspect all locks, climate devices, and sensors for a flat and return structured issues."""
    unit = await tx.get(units, unit_id)
    if unit is None:
        return {
            "unit_id": unit_id,
            "unit_name": None,
            "phase": phase,
            "ok": True,
            "occupied": False,
            "issues": [],
            "devices": {"locks": [], "climate": [], "sensors": []},
            "summary": f"Unknown unit {unit_id}",
        }

    lock_rows = await lock_adapter.locks_for_unit(tx, unit_id)
    climate_rows = await climate_adapter.for_unit(tx, unit_id, now)
    sensor_rows = await sensor_adapter.for_unit(tx, unit_id)
    occupied_reading = await sensor_adapter.is_unit_occupied(tx, unit_id)
    occupied = bool(occupied_reading) if occupied_reading is not None else False

    code_by_lock: dict[str, Row] = {}
    if reservation is not None:
        rsv_codes = await tx.all(
            tx.select(
                access_codes,
                access_codes.c.reservation_id == reservation["resource_id"],
                access_codes.c.status.in_(("active", "scheduled")),
            )
        )
        code_by_lock = {c["lock_id"]: c for c in rsv_codes}

    issues: list[dict[str, Any]] = []

    async def add_issue(
        *,
        device_id: str,
        device_name: str,
        category: str,
        code: str,
        severity: str,
        detail: str,
        recommended_action: str,
        trade: str | None = None,
        scope_type: str | None = None,
    ) -> None:
        party, pm_team, contact = await _ownership(tx, unit, category, scope_type=scope_type)
        action = recommended_action
        if party == "building_management" and action == "vendor_job":
            action = "building_contact"
        issues.append(
            {
                "device_id": device_id,
                "device_name": device_name,
                "category": category,
                "code": code,
                "severity": severity,
                "detail": detail,
                "owner_party": party,
                "owner_team": pm_team,
                "recommended_action": action,
                "trade": None if party == "building_management" else trade,
                "building_contact": contact,
            }
        )

    # 1. Smart locks & keypads
    for lk in lock_rows:
        flag = lock_adapter.flag(lk)
        if flag == "offline":
            await add_issue(
                device_id=lk["resource_id"],
                device_name=lk["name"],
                category="lock",
                code="offline",
                severity="urgent" if phase == "pre_arrival" else "high",
                detail=f"Smart lock {lk['name']} is offline",
                recommended_action="vendor_job",
                trade="handyman",
                scope_type=lk["scope_type"],
            )
        elif flag == "low_battery":
            await add_issue(
                device_id=lk["resource_id"],
                device_name=lk["name"],
                category="lock",
                code="low_battery",
                severity="high",
                detail=f"Smart lock {lk['name']} battery low ({lk['battery']}%)",
                recommended_action="vendor_job",
                trade="handyman",
                scope_type=lk["scope_type"],
            )
        if (
            phase == "post_departure"
            and lk["unit_id"] == unit_id
            and lk["lock_state"] == "unlocked"
        ):
            await add_issue(
                device_id=lk["resource_id"],
                device_name=lk["name"],
                category="lock",
                code="unlocked_after_checkout",
                severity="high",
                detail=f"Apartment door lock {lk['name']} left unlocked after check-out",
                recommended_action="cleaning_checklist",
                trade="cleaning",
                scope_type="unit",
            )
        if (
            phase == "pre_arrival"
            and reservation is not None
            and lk["unit_id"] == unit_id
            and lk["resource_id"] not in code_by_lock
        ):
            await add_issue(
                device_id=lk["resource_id"],
                device_name=lk["name"],
                category="lock",
                code="missing_access_code",
                severity="high",
                detail=f"No active/scheduled door code provisioned on {lk['name']} for arriving stay",
                recommended_action="provision_access_code",
                scope_type="unit",
            )

    # 2. Climate / smart thermostats
    for clm in climate_rows:
        if (clm["status"] or "").lower() != "online":
            await add_issue(
                device_id=clm["resource_id"],
                device_name=clm["name"],
                category="climate",
                code="offline",
                severity="high" if phase == "pre_arrival" else "normal",
                detail=f"Climate device {clm['name']} is {clm['status']}",
                recommended_action="vendor_job",
                trade="handyman",
            )
        elif phase == "post_departure" and clm["mode"] in ("heat", "cool") and not occupied:
            await add_issue(
                device_id=clm["resource_id"],
                device_name=clm["name"],
                category="climate",
                code="climate_left_on",
                severity="normal",
                detail=(
                    f"{clm['name']} left in {clm['mode']} mode"
                    + (f" ({clm['setpoint_c']:.0f} °C)" if clm["setpoint_c"] is not None else "")
                    + " after check-out"
                ),
                recommended_action="set_climate_eco",
            )

    # 3. Apartment sensors (smoke, leak, wifi, window, occupancy)
    for sns in sensor_rows:
        kind = sns["kind"]
        status = (sns["status"] or "online").lower()
        reading = sns["reading"] or {}
        battery = sns["battery"]

        if kind == "occupancy":
            if status == "offline":
                await add_issue(
                    device_id=sns["resource_id"],
                    device_name=sns["name"],
                    category=kind,
                    code="offline",
                    severity="normal",
                    detail=f"Occupancy sensor {sns['name']} is offline",
                    recommended_action="pm_handover",
                )
            continue

        if status == "offline":
            sev = "high" if kind in ("smoke_detector", "wifi_router", "leak_sensor") else "normal"
            action = (
                "cleaning_checklist"
                if kind == "wifi_router" and phase == "post_departure"
                else "vendor_job"
            )
            trade = "cleaning" if action == "cleaning_checklist" else "handyman"
            await add_issue(
                device_id=sns["resource_id"],
                device_name=sns["name"],
                category=kind,
                code="offline",
                severity=sev,
                detail=f"{sns['name']} is offline",
                recommended_action=action,
                trade=trade,
            )
            continue

        if kind == "smoke_detector":
            if status == "alert" or reading.get("alarm"):
                await add_issue(
                    device_id=sns["resource_id"],
                    device_name=sns["name"],
                    category=kind,
                    code="smoke_alarm",
                    severity="urgent",
                    detail=f"Smoke alarm triggered on {sns['name']}",
                    recommended_action="emergency",
                )
            elif status == "tampered" or reading.get("tampered"):
                await add_issue(
                    device_id=sns["resource_id"],
                    device_name=sns["name"],
                    category=kind,
                    code="smoke_tampered",
                    severity="high",
                    detail=f"Smoke detector {sns['name']} was tampered with or detached",
                    recommended_action="vendor_job",
                    trade="handyman",
                )
            elif reading.get("chirping") or (
                battery is not None and battery < sensor_adapter.LOW_BATTERY
            ):
                bat_txt = f" ({battery}% battery)" if battery is not None else ""
                await add_issue(
                    device_id=sns["resource_id"],
                    device_name=sns["name"],
                    category=kind,
                    code="smoke_battery_low",
                    severity="high",
                    detail=f"{sns['name']} is chirping / low battery{bat_txt}",
                    recommended_action="vendor_job",
                    trade="handyman",
                )

        elif kind == "leak_sensor":
            if status == "alert" or reading.get("leak"):
                await add_issue(
                    device_id=sns["resource_id"],
                    device_name=sns["name"],
                    category=kind,
                    code="water_leak",
                    severity="urgent",
                    detail=f"Water leak detected by {sns['name']}",
                    recommended_action="emergency",
                    trade="plumber",
                )
            elif reading.get("humidity_pct") is not None:
                try:
                    humidity = float(reading["humidity_pct"])
                except (TypeError, ValueError):
                    humidity = None
                if humidity is not None and humidity >= sensor_adapter.HIGH_HUMIDITY_PCT:
                    await add_issue(
                        device_id=sns["resource_id"],
                        device_name=sns["name"],
                        category=kind,
                        code="high_humidity",
                        severity="normal",
                        detail=f"High humidity ({reading['humidity_pct']}%) reported by {sns['name']}",
                        recommended_action="cleaning_checklist",
                        trade="cleaning",
                    )

        elif kind == "wifi_router":
            if reading.get("wan_up") is False:
                await add_issue(
                    device_id=sns["resource_id"],
                    device_name=sns["name"],
                    category=kind,
                    code="wifi_wan_down",
                    severity="high" if phase == "pre_arrival" else "normal",
                    detail=f"{sns['name']} has no internet connection (WAN down)",
                    recommended_action="cleaning_checklist"
                    if phase == "post_departure"
                    else "vendor_job",
                    trade="cleaning" if phase == "post_departure" else "handyman",
                )

        elif kind == "window_contact":
            if reading.get("open") and phase in ("post_departure", "pre_arrival"):
                await add_issue(
                    device_id=sns["resource_id"],
                    device_name=sns["name"],
                    category=kind,
                    code="window_open",
                    severity="normal",
                    detail=f"{sns['name']} left open",
                    recommended_action="cleaning_checklist",
                    trade="cleaning",
                )

        if (
            kind not in ("smoke_detector", "wifi_router")
            and battery is not None
            and battery < sensor_adapter.LOW_BATTERY
        ):
            await add_issue(
                device_id=sns["resource_id"],
                device_name=sns["name"],
                category=kind,
                code="low_battery",
                severity="normal",
                detail=f"{sns['name']} battery low ({battery}%)",
                recommended_action="vendor_job",
                trade="handyman",
            )

    summary = (
        f"All devices healthy in {unit['name']}"
        if not issues
        else f"{len(issues)} device issue{'s' if len(issues) != 1 else ''} in {unit['name']}: "
        + "; ".join(i["detail"] for i in issues[:4])
    )
    return {
        "unit_id": unit["resource_id"],
        "unit_name": unit["name"],
        "city": unit["city"],
        "property_id": unit["property_id"],
        "phase": phase,
        "ok": len(issues) == 0,
        "occupied": occupied,
        "issue_fingerprint": issue_fingerprint(issues) if issues else None,
        "issues": issues,
        "devices": {
            "locks": [
                {
                    "lock_id": lk["resource_id"],
                    "name": lk["name"],
                    "scope": lk["scope_type"],
                    "status": lk["status"],
                    "battery": lk["battery"],
                    "lock_state": lk["lock_state"],
                    "flag": lock_adapter.flag(lk),
                }
                for lk in lock_rows
            ],
            "climate": [climate_adapter.describe(c, now) for c in climate_rows],
            "sensors": [sensor_adapter.describe(s) for s in sensor_rows],
        },
        "summary": summary,
    }
