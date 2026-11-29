"""Load the pack's technicians, cleaners and cleaning partners as vendors.

Structured trades, areas and hours come from ``config/vendors.seed.json``; the
sentence from the pack is kept in ``hours_text``.
"""

from datetime import date, time
from typing import Any

from sqlalchemy.dialects.postgresql import Range

from app.db.models import (
    trades,
    vendor_areas,
    vendor_hours,
    vendor_services,
    vendor_workers,
    vendors,
)
from app.db.session import Tx


async def seed_vendors(
    tx: Tx, seed: dict[str, Any], people: dict[str, dict[str, Any]]
) -> dict[str, Any]:
    """Returns name -> (vendor_id, worker_id) for resolving job assignees."""
    await tx.insert_many(trades, [{"slug": t["slug"], "title": t["title"]} for t in seed["trades"]])
    by_name: dict[str, tuple[int, int | None]] = {}
    for v in seed["vendors"]:
        person = people.get(v.get("pack_ref") or "", {})
        attrs = person.get("attributes") or {}
        row = await tx.insert(
            vendors,
            {
                "name": v["name"],
                "legal_name": v.get("legal_name") or attrs.get("company"),
                "internal": v.get("internal", False),
                "status": v.get("status", "active"),
                "languages": v.get("languages") or attrs.get("languages") or [],
                "contacts": person.get("contacts") or [],
                "base_city": v.get("base_city"),
                "base_lat": v.get("base_lat"),
                "base_lon": v.get("base_lon"),
                "max_parallel_jobs": v.get("max_parallel_jobs", 2),
                "hours_text": attrs.get("availability"),
                "notes": v.get("notes") or person.get("description"),
                "pack_ref": v.get("pack_ref"),
                "source": "pack",
            },
        )
        vid = row["id"]
        by_name[v["name"]] = (vid, None)
        await tx.insert_many(
            vendor_services,
            [
                {
                    "vendor_id": vid,
                    "trade": s["trade"],
                    "skills": s.get("skills") or [],
                    "lead_time_days": s.get("lead_time_days", 0),
                }
                for s in v["services"]
            ],
        )
        await tx.insert_many(
            vendor_areas,
            [
                {"vendor_id": vid, "city": a["city"], "postcodes": a.get("postcodes")}
                for a in v["areas"]
            ],
        )
        await tx.insert_many(vendor_hours, list(hours_rows(vid, None, v.get("hours") or [])))
        for w in v.get("workers") or []:
            wrow = await tx.insert(
                vendor_workers,
                {
                    "vendor_id": vid,
                    "name": w["name"],
                    "languages": w.get("languages") or [],
                    "pack_ref": w.get("pack_ref"),
                    "skills": w.get("skills") or [],
                    "base_lat": w.get("base_lat"),
                    "base_lon": w.get("base_lon"),
                },
            )
            by_name[w["name"]] = (vid, wrow["id"])
            # A worker's own days, inside the vendor's hours.
            if w.get("weekdays"):
                vendor_rows = v.get("hours") or []
                mine = [
                    {**h, "weekdays": [d for d in h["weekdays"] if d in w["weekdays"]]}
                    for h in vendor_rows
                ]
                await tx.insert_many(vendor_hours, list(hours_rows(vid, wrow["id"], mine)))
    return by_name


def hours_rows(vendor_id: int, worker_id: int | None, hours: list[dict[str, Any]]):
    for h in hours:
        valid = None
        if h.get("valid_on"):
            lo, hi = (date.fromisoformat(d) for d in h["valid_on"])
            valid = Range(lo, hi, bounds="[)")
        for day in h["weekdays"]:
            yield {
                "vendor_id": vendor_id,
                "worker_id": worker_id,
                "weekday": day,
                "from_time": time.fromisoformat(h["from"]),
                "to_time": time.fromisoformat(h["to"]),
                "mode": h.get("mode", "regular"),
                "callout_eur": h.get("callout_eur"),
                "price_note": h.get("price_note"),
                "valid_on": valid,
            }
