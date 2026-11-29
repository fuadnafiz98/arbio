"""Seed ``inventory_items`` from pack unit equipment/amenities and default property extra stock."""

import re
from typing import Any

from sqlalchemy.dialects.postgresql import insert

from app.db.models import inventory_items, properties, units
from app.db.session import Tx
from app.ingest.goal_keys import slugify

# Canonical slug -> multilingual search aliases.
ITEM_ALIASES: dict[str, list[str]] = {
    "extra_towels": [
        "towel",
        "towels",
        "extra towel",
        "extra towels",
        "bath towel",
        "bath towels",
        "handtuch",
        "handtücher",
        "zusätzliche handtücher",
        "serviette",
        "asciugamani",
        "toallas",
    ],
    "extra_pillows": [
        "pillow",
        "pillows",
        "extra pillow",
        "extra pillows",
        "kissen",
        "extra kissen",
        "kopfkissen",
        "oreiller",
        "cuscino",
    ],
    "extra_blankets": [
        "blanket",
        "blankets",
        "extra blanket",
        "extra blankets",
        "duvet",
        "decke",
        "decken",
        "extra decke",
        "bettdecke",
        "couverture",
        "coperta",
    ],
    "baby_cot": [
        "baby cot",
        "cot",
        "crib",
        "baby bed",
        "babybett",
        "kinderbett",
        "lettino",
        "culla",
        "lit bébé",
    ],
    "travel_cot": [
        "travel cot",
        "cot",
        "crib",
        "baby cot",
        "reisebett",
        "babybett",
        "lettino",
        "culla",
    ],
    "high_chair": [
        "high chair",
        "highchair",
        "baby chair",
        "hochstuhl",
        "kinderstuhl",
        "seggiolone",
        "chaise haute",
    ],
    "hair_dryer": [
        "hair dryer",
        "hairdryer",
        "blow dryer",
        "fön",
        "föhn",
        "haartrockner",
        "sèche-cheveux",
        "asciugacapelli",
    ],
    "iron_and_ironing_board": [
        "iron",
        "ironing board",
        "steamer",
        "bügeleisen",
        "bügelbrett",
        "fer à repasser",
        "ferro da stiro",
    ],
    "iron": [
        "iron",
        "ironing board",
        "bügeleisen",
        "bügelbrett",
    ],
    "electric_heater": [
        "electric heater",
        "space heater",
        "heater",
        "heizlüfter",
        "elektroheizung",
        "radiator",
    ],
    "coffee_capsules": [
        "coffee",
        "coffee capsules",
        "capsules",
        "nespresso capsules",
        "coffee pods",
        "kaffee",
        "kaffeekapseln",
        "kapseln",
    ],
    "nespresso_machine": [
        "nespresso",
        "coffee machine",
        "coffee maker",
        "kaffeemaschine",
    ],
    "dog_bowl_and_blanket": [
        "dog bowl",
        "dog blanket",
        "pet bowl",
        "hundenapf",
        "hundedecke",
    ],
    "washing_machine": [
        "washing machine",
        "washer",
        "laundry",
        "waschmaschine",
    ],
    "dryer": [
        "dryer",
        "tumble dryer",
        "trockner",
        "wäschetrockner",
    ],
    "dishwasher": [
        "dishwasher",
        "spülmaschine",
        "geschirrspüler",
    ],
    "air_conditioning": [
        "ac",
        "air conditioning",
        "air conditioner",
        "klimaanlage",
    ],
    "dehumidifier": [
        "dehumidifier",
        "luftentfeuchter",
    ],
    "external_monitor": [
        "monitor",
        "external monitor",
        "screen",
        "display",
        "bildschirm",
    ],
    "bluetooth_speaker": [
        "speaker",
        "bluetooth speaker",
        "lautsprecher",
    ],
    "mattress_protector": [
        "mattress protector",
        "matratzenschoner",
    ],
    "garage_remote": [
        "garage remote",
        "remote control",
        "fernbedienung",
    ],
    "fan": [
        "fan",
        "ventilator",
    ],
    "lift": [
        "lift",
        "elevator",
        "aufzug",
        "fahrstuhl",
        "ascensore",
        "ascenseur",
        "ascensor",
    ],
}

NO_LIFT = re.compile(r"\b(?:no|without|kein(?:en)?)\s+(?:lift|elevator|aufzug)\b", re.IGNORECASE)
HAS_LIFT = re.compile(r"\b(?:lift|elevator|aufzug)\b", re.IGNORECASE)

# Default property-level extra stock seeded for every property so guests can request
# common extra items (requiring property owner approval) across any building.
PROPERTY_EXTRA_DEFAULTS: list[dict[str, Any]] = [
    {
        "name": "Extra towels",
        "slug": "extra_towels",
        "category": "consumable",
        "quantity_total": 10,
        "quantity_available": 10,
        "location": "Building linen storage room",
        "delivery_mode": "staff_delivery",
        "requires_approval": True,
        "notes": "Fresh towel sets kept in property linen storage; delivered on approval.",
    },
    {
        "name": "Extra pillows",
        "slug": "extra_pillows",
        "category": "reusable",
        "quantity_total": 4,
        "quantity_available": 4,
        "location": "Building linen storage room",
        "delivery_mode": "staff_delivery",
        "requires_approval": True,
        "notes": "Spare pillows stored at the property; delivered on approval.",
    },
    {
        "name": "Extra blankets",
        "slug": "extra_blankets",
        "category": "reusable",
        "quantity_total": 4,
        "quantity_available": 4,
        "location": "Building linen storage room",
        "delivery_mode": "staff_delivery",
        "requires_approval": True,
        "notes": "Spare blankets stored at the property; delivered on approval.",
    },
    {
        "name": "Baby cot",
        "slug": "baby_cot",
        "category": "reusable",
        "quantity_total": 2,
        "quantity_available": 2,
        "location": "Building storage room",
        "delivery_mode": "staff_delivery",
        "requires_approval": True,
        "notes": "Shared property baby cots; set up by housekeeping upon approval.",
    },
    {
        "name": "Electric heater",
        "slug": "electric_heater",
        "category": "reusable",
        "quantity_total": 2,
        "quantity_available": 2,
        "location": "Building storage room",
        "delivery_mode": "staff_delivery",
        "requires_approval": True,
        "notes": "Portable electric heaters available on request.",
    },
]


def _lift_item(unit: dict[str, Any]) -> dict[str, Any] | None:
    """The building's lift as a unit inventory item, read from the unit profile.

    "No lift" gives an ``unavailable`` item, any other mention an ``available`` one. A
    unit whose profile says nothing gets no item, so ``check_inventory`` answers
    ``not_found`` and the agent finds out instead of guessing.
    """
    prof = unit.get("profile") or {}
    where = (prof.get("locationInBuilding") or "").strip()
    text = " ".join([where, prof.get("description") or ""])
    if NO_LIFT.search(text):
        status, note = "unavailable", "No lift in the building"
    elif HAS_LIFT.search(text):
        status, note = "available", "The building has a lift"
    else:
        return None
    return {
        "name": "Lift",
        "status": status,
        "notes": f"{note}. Flat: {where}" if where else note,
    }


def _slug(name: str) -> str:
    return slugify(name).replace("-", "_")


def aliases_for(name: str, slug: str | None = None) -> list[str]:
    key = slug or _slug(name)
    base = list(ITEM_ALIASES.get(key, []))
    lower = name.strip().lower()
    if lower and lower not in base:
        base.insert(0, lower)
    return list(dict.fromkeys(base))


def _status_of(raw_status: str | None) -> str:
    s = (raw_status or "operational").lower()
    if s in ("operational", "available", "ok", "working"):
        return "available"
    if s in ("out_of_order", "broken", "damaged", "defective"):
        return "out_of_order"
    if s in ("out_of_stock", "empty"):
        return "out_of_stock"
    return "unavailable"


def _join_instructions(raw: Any) -> str | None:
    if isinstance(raw, list):
        parts = [str(x).strip() for x in raw if x]
        return "\n".join(parts) or None
    if isinstance(raw, str) and raw.strip():
        return raw.strip()
    return None


async def seed_inventory(tx: Tx) -> int:
    """Populate ``inventory_items`` from loaded pack units and properties."""
    rows: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, str, str, str]] = set()

    for u in await tx.all(tx.select(units)):
        uid = u["resource_id"]
        for item in u["raw"].get("equipmentAndAmenities") or []:
            if item.get("suppressed"):
                continue
            name = (item.get("name") or "").strip()
            if not name:
                continue
            slug = _slug(name)
            avail_type = (item.get("availabilityType") or "fixed").lower()
            is_on_demand = bool(item.get("isOnDemand")) or avail_type == "on_request"
            inv_type = "extra" if is_on_demand else "in_room"
            key = ("unit", uid, slug, inv_type)
            if key in seen_keys:
                continue
            seen_keys.add(key)

            status = _status_of(item.get("status"))
            if avail_type == "consumable":
                category = "consumable"
                qty = 4 if status == "available" else 0
            elif is_on_demand:
                category = "reusable"
                qty = 1 if status == "available" else 0
            else:
                category = "fixed"
                qty = 1 if status == "available" else 0

            notes_parts = [p for p in (item.get("statusNote"), item.get("notes")) if p]
            rows.append(
                {
                    "organisation_id": tx.org,
                    "scope_type": "unit",
                    "scope_id": uid,
                    "inventory_type": inv_type,
                    "name": name,
                    "slug": slug,
                    "aliases": aliases_for(name, slug),
                    "category": category,
                    "quantity_total": max(1, qty),
                    "quantity_available": qty,
                    "status": status,
                    "location": item.get("location"),
                    "instructions": _join_instructions(item.get("instructions")),
                    "delivery_mode": "staff_delivery" if is_on_demand else "in_room",
                    "requires_approval": is_on_demand,
                    "fee_eur": None,
                    "notes": "; ".join(notes_parts) if notes_parts else None,
                    "source": "pack",
                }
            )

        lift = _lift_item(u["raw"])
        if lift is not None and ("unit", uid, "lift", "in_room") not in seen_keys:
            seen_keys.add(("unit", uid, "lift", "in_room"))
            ok = lift["status"] == "available"
            rows.append(
                {
                    "organisation_id": tx.org,
                    "scope_type": "unit",
                    "scope_id": uid,
                    "inventory_type": "in_room",
                    "name": lift["name"],
                    "slug": "lift",
                    "aliases": aliases_for(lift["name"], "lift"),
                    "category": "fixed",
                    "quantity_total": 1,
                    "quantity_available": 1 if ok else 0,
                    "status": lift["status"],
                    "location": "Building",
                    "instructions": None,
                    "delivery_mode": "in_room",
                    "requires_approval": False,
                    "fee_eur": None,
                    "notes": lift["notes"],
                    "source": "pack",
                }
            )

    for prop in await tx.all(tx.select(properties, properties.c.layer == "property")):
        pid = prop["resource_id"]
        for spec in PROPERTY_EXTRA_DEFAULTS:
            key = ("property", pid, spec["slug"], "extra")
            if key in seen_keys:
                continue
            seen_keys.add(key)
            rows.append(
                {
                    "organisation_id": tx.org,
                    "scope_type": "property",
                    "scope_id": pid,
                    "inventory_type": "extra",
                    "name": spec["name"],
                    "slug": spec["slug"],
                    "aliases": aliases_for(spec["name"], spec["slug"]),
                    "category": spec["category"],
                    "quantity_total": spec["quantity_total"],
                    "quantity_available": spec["quantity_available"],
                    "status": "available",
                    "location": spec["location"],
                    "instructions": None,
                    "delivery_mode": spec["delivery_mode"],
                    "requires_approval": spec["requires_approval"],
                    "fee_eur": spec.get("fee_eur"),
                    "notes": spec["notes"],
                    "source": "pack",
                }
            )

    if not rows:
        return 0
    stmt = (
        insert(inventory_items)
        .values(rows)
        .on_conflict_do_nothing(constraint="uq_inventory_items_scope_slug_type")
    )
    await tx.execute(stmt)
    return len(rows)
