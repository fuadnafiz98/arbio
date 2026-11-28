"""``resolve_unit``: merge city, property, building and unit; the unit's own values win."""

from typing import Any

from app.db.models import properties, units
from app.db.session import Tx


def _merge(base: dict[str, Any], top: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for k, v in top.items():
        if v in (None, "", [], {}):
            continue
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


async def resolve_unit(tx: Tx, unit_id: str) -> dict[str, Any] | None:
    unit = await tx.get(units, unit_id)
    if not unit:
        return None
    layers = []
    for ref in (unit["city_id"], unit["property_id"], unit["building_id"]):
        if ref:
            row = await tx.get(properties, ref)
            if row:
                layers.append(row)
    merged: dict[str, Any] = {}
    steps: list[dict[str, Any]] = []
    notes: list[dict[str, str]] = []
    nearby: list[dict[str, Any]] = []
    for layer in layers + [
        {"layer": "unit", "resource_id": unit_id, "raw": unit["raw"], "name": unit["name"]}
    ]:
        raw = layer["raw"]
        merged = _merge(
            merged,
            {k: v for k, v in raw.items() if k in ("profile", "houseRules", "operationalInfo")},
        )
        steps += (raw.get("accessInfo") or {}).get("checkInSteps") or []
        info = (raw.get("operationalInfo") or {}).get("notes")
        if info:
            notes.append({"layer": layer["layer"], "ref": layer["resource_id"], "text": info})
        nearby += raw.get("nearby") or []
    prof = unit["raw"].get("profile") or {}
    prop = next((r for r in layers if r["layer"] == "property"), None)
    addr = ((prop["raw"].get("profile") or {}).get("address") or {}) if prop else {}
    return {
        "unit_id": unit_id,
        "name": unit["name"],
        "city": unit["city"],
        "property_id": unit["property_id"],
        "building_id": unit["building_id"],
        "address": addr.get("fullAddress"),
        "postcode": addr.get("zipCode"),
        "location_in_building": prof.get("locationInBuilding"),
        "floor": prof.get("floor"),
        "max_occupancy": unit["max_occupancy"],
        "unit_type": unit["unit_type"],
        "facilities": prof.get("facilities"),
        "technical": prof.get("technical"),
        "wifi": {k: v for k, v in (prof.get("wifiDetails") or {}).items() if k != "password"},
        "equipment": [
            {
                "name": e["name"],
                "status": e["status"],
                "note": e.get("statusNote"),
                "location": e.get("location"),
                "availability_type": e.get("availabilityType"),
                "is_on_demand": bool(e.get("isOnDemand")),
            }
            for e in unit["raw"].get("equipmentAndAmenities") or []
        ],
        "check_in_steps": sorted(
            [
                {
                    "order": s.get("order"),
                    "name": s.get("name"),
                    "access_point": s.get("accessPoint"),
                    "instructions": [m.get("instructions") for m in s.get("accessMethods") or []],
                    "lock_id": (s.get("lock") or {}).get("smartLockResourceId"),
                    "storage": (s.get("lock") or {}).get("storageType"),
                }
                for s in steps
            ],
            key=lambda s: s["order"] or 0,
        ),
        "house_rules": merged.get("houseRules"),
        "faqs": (unit["raw"].get("operationalInfo") or {}).get("faqs") or [],
        "notes": notes,
        "nearby": nearby,
    }
