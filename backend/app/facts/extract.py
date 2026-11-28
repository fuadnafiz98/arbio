"""Read knowledge entries, unit records, unit notes, job notes and emails into facts.

Extraction is code: structured fields map directly, and prose is read with a small
catalogue of patterns. It runs once per revision of each source, at load and when a
source changes. Facts with the same subject and attribute and different values become
``conflicting`` (section 12).
"""

import re
from datetime import datetime
from typing import Any

from app.db.session import Tx
from app.facts.store import add_source
from app.ingest.goal_keys import slugify

# (pattern, attribute, value template). {1} is the first group; a plain string is literal.
PROSE: list[tuple[str, str, str]] = [
    (r"(?:WLAN|wi-?fi)\s*:\s*\**([A-Za-z0-9][\w-]+)\**", "wifi_ssid", "{1}"),
    (r"new network ([\w-]+)", "wifi_ssid", "{1}"),
    (r"router\s*:\s*([^,/\n]+?)\s*(?:,|/|\n|$)", "router", "{1}"),
    (r"replaced by an? (FRITZ!Box[\w ]*?)\.", "router", "{1}"),
    (r"\bno pets\b", "pets_allowed", "no"),
    (r"(\d+) dogs? allowed", "pets_allowed", "yes"),
    (r"(\d+) dogs? allowed", "pets_rule", "{1} dog allowed"),
    (r"pet fee (\d+) EUR", "pet_fee_eur", "{1}"),
    (
        r"no luggage storage|luggage cannot be stored"
        r"|none of our [\w ]+ buildings have luggage storage",
        "luggage_storage",
        "none in the building",
    ),
    (r"quiet hours:?\**\s*(\d{1,2}:\d{2}) to (\d{1,2}:\d{2})", "quiet_hours", "{1} to {2}"),
    (r"ruhezeiten:\s*(\d{1,2}:\d{2}) bis (\d{1,2}:\d{2})", "quiet_hours", "{1} to {2}"),
    (
        r"\(VH, flats ([\d and]+)\): central gas heating and central hot water",
        "central_heating_flats",
        "{1}",
    ),
    (r"run by ([A-Z][\w ]+?), not by us", "heating_operator", "{1}"),
    (r"remote control in the ([^(.]+?)\s*\(", "garage_remote_location", "{1}"),
    (r"garage entry from ([\w ]+?)\s*\(", "garage_entry", "{1}"),
    (r"terrace is closed from ([\w ]+?)[,.]", "terrace_open", "closed {1}"),
    (
        r"battery cannot be changed",
        "smoke_detector_battery",
        "not replaceable, the detector must be replaced",
    ),
    (r"spare detectors: ([^.]+)\.", "spare_smoke_detectors", "{1}"),
    (r"baby cot: ([^.]+)\.", "baby_cot", "{1}"),
    (r"sunday closed", "key_pickup_sunday", "closed on Sundays"),
    (
        r"motor carbon brushes worn|machine marked out of order",
        "equipment:washing_machine",
        "out_of_order",
    ),
    (
        r"bed bug treatment needs two visits, (\d+) days apart",
        "pest_treatment",
        "two visits, {1} days apart",
    ),
]


def _fill(template: str, m: re.Match) -> str:
    out = template
    for i, g in enumerate(m.groups(), start=1):
        out = out.replace(f"{{{i}}}", (g or "").strip())
    return out


async def from_text(
    tx: Tx,
    *,
    subject: str,
    text: str,
    source_type: str,
    source_ref: str,
    source_at: datetime | None,
) -> int:
    n = 0
    for pattern, attribute, template in PROSE:
        for m in re.finditer(pattern, text, re.IGNORECASE):
            await add_source(
                tx,
                subject=subject,
                attribute=attribute,
                value=_fill(template, m),
                source_type=source_type,
                source_ref=source_ref,
                source_at=source_at,
            )
            n += 1
            break
    return n


async def from_unit(tx: Tx, unit: dict[str, Any], source_at: datetime | None) -> int:
    """Structured fields of a unit record. ``unit`` is the scrubbed pack record."""
    uid = unit["resourceId"]
    ref = f"{uid}:record"
    prof = unit.get("profile") or {}
    facts: list[tuple[str, Any]] = [
        ("max_occupancy", unit.get("maxOccupancy")),
        ("pets_allowed", "yes" if (unit.get("maxPetsAllowed") or 0) > 0 else "no"),
        ("wifi_ssid", (prof.get("wifiDetails") or {}).get("ssid")),
        ("router_location", (prof.get("wifiDetails") or {}).get("routerLocation")),
        ("location_in_building", prof.get("locationInBuilding")),
    ]
    for key, value in (prof.get("facilities") or {}).items():
        facts.append((key, value))
    for key, value in (prof.get("technical") or {}).items():
        facts.append(("hot_water" if key == "boiler" else key, value))
    for item in unit.get("equipmentAndAmenities") or []:
        facts.append((f"equipment:{slugify(item['name']).replace('-', '_')}", item["status"]))
    n = 0
    for attribute, value in facts:
        if value is None:
            continue
        await add_source(
            tx,
            subject=uid,
            attribute=attribute,
            value=str(value),
            source_type="unit_record",
            source_ref=ref,
            source_at=source_at,
        )
        n += 1
    for item in unit.get("equipmentAndAmenities") or []:
        if item.get("statusNote"):
            attr = f"equipment:{slugify(item['name']).replace('-', '_')}:note"
            await add_source(
                tx,
                subject=uid,
                attribute=attr,
                value=item["statusNote"],
                source_type="unit_record",
                source_ref=ref,
                source_at=source_at,
            )
            n += 1
    notes = (unit.get("operationalInfo") or {}).get("notes") or ""
    n += await from_text(
        tx,
        subject=uid,
        text=notes,
        source_type="unit_note",
        source_ref=f"{uid}:notes",
        source_at=source_at,
    )
    return n
