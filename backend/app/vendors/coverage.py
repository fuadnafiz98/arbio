"""Which trade has nobody, in which city, in a time range (plan section 18, coverage check).

One row per trade and per city that has flats. ``status`` is ``regular`` when some
active vendor works regular hours at some point in the range, ``emergency_only`` when
only emergency hours exist, ``none`` otherwise. ``regular_from`` and ``emergency_from``
give the first such moment, and ``detail`` says it in words: when regular cover starts,
what is possible before that at the emergency rate, long stretches without regular
cover, and vendors on file that may not be contacted (``candidate``, ``incomplete`` or
``paused``).
"""

from datetime import datetime, timedelta
from typing import Any

from app.db.models import trades, units, vendor_areas, vendor_services, vendors
from app.db.session import Row, Tx
from app.vendors.availability import (
    Slot,
    fmt,
    lead_time_days,
    local,
    not_before,
    slots,
)
from app.vendors.match import area_covers, norm_city

LONG_GAP = timedelta(hours=24)


def _merge(pieces: list[Slot]) -> list[tuple[datetime, datetime]]:
    merged: list[tuple[datetime, datetime]] = []
    for p in sorted(pieces, key=lambda x: x.start):
        if merged and p.start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], p.end))
        else:
            merged.append((p.start, p.end))
    return merged


def _names(rows: list[Row]) -> str:
    return ", ".join(r["name"] for r in rows)


async def coverage(tx: Tx, services: Any, from_: datetime, to: datetime) -> list[dict]:
    trade_rows = await tx.all(tx.select(trades).order_by(trades.c.slug))
    cities: dict[str, str] = {}
    for u in await tx.all(tx.select(units)):
        if u["city"]:
            cities.setdefault(norm_city(u["city"]), u["city"])
    vrows = {v["id"]: v for v in await tx.all(tx.select(vendors))}
    svc = await tx.all(tx.select(vendor_services))
    area_rows = await tx.all(tx.select(vendor_areas))
    now = services.now()
    slot_cache: dict[tuple[int, str], list[Slot]] = {}

    async def vendor_slots(vid: int, trade: str) -> list[Slot]:
        key = (vid, trade)
        if key not in slot_cache:
            start = max(from_, not_before(now, await lead_time_days(tx, vid, trade)))
            slot_cache[key] = await slots(tx, vid, start, to) if start < to else []
        return slot_cache[key]

    out = []
    for t in trade_rows:
        trade = t["slug"]
        doing = sorted({s["vendor_id"] for s in svc if s["trade"] == trade})
        for city in sorted(cities.values()):
            in_area: list[Row] = []
            partial: list[tuple[Row, list[str]]] = []
            for vid in doing:
                for a in (a for a in area_rows if a["vendor_id"] == vid):
                    if area_covers({"city": a["city"], "postcodes": None}, city, None):
                        in_area.append(vrows[vid])
                        if a["postcodes"]:
                            partial.append((vrows[vid], list(a["postcodes"])))
                        break
            active = [v for v in in_area if v["status"] == "active"]
            inactive = [v for v in in_area if v["status"] != "active"]
            per_vendor = {v["id"]: await vendor_slots(v["id"], trade) for v in active}
            regular = {
                vid: [s for s in sl if s.mode == "regular"] for vid, sl in per_vendor.items()
            }
            emergency = {
                vid: [s for s in sl if s.mode != "regular"] for vid, sl in per_vendor.items()
            }
            regular_ids = [vid for vid, sl in regular.items() if sl]
            emergency_ids = [vid for vid, sl in emergency.items() if sl]
            regular_from = min((sl[0].start for sl in regular.values() if sl), default=None)
            emergency_from = min((sl[0].start for sl in emergency.values() if sl), default=None)
            if regular_ids:
                status, ids = "regular", regular_ids
            elif emergency_ids:
                status, ids = "emergency_only", emergency_ids
            else:
                status, ids = "none", []
            detail = _detail(
                t["title"],
                city,
                from_,
                to,
                in_area,
                active,
                inactive,
                partial,
                regular,
                emergency,
                vrows,
                regular_from,
            )
            out.append(
                {
                    "trade": trade,
                    "city": city,
                    "status": status,
                    "vendor_ids": ids,
                    "regular_from": local(regular_from) if regular_from else None,
                    "emergency_from": local(emergency_from) if emergency_from else None,
                    "regular_now": bool(regular_from and regular_from <= from_),
                    "inactive_vendor_ids": [v["id"] for v in inactive],
                    "detail": detail,
                }
            )
    return out


def _detail(
    title: str,
    city: str,
    from_: datetime,
    to: datetime,
    in_area: list[Row],
    active: list[Row],
    inactive: list[Row],
    partial: list[tuple[Row, list[str]]],
    regular: dict[int, list[Slot]],
    emergency: dict[int, list[Slot]],
    vrows: dict[int, Row],
    regular_from: datetime | None,
) -> str:
    parts: list[str] = []
    if not in_area:
        parts.append(f"No {title.lower()} vendor on file in {city}.")
    elif not active:
        parts.append(f"No active {title.lower()} vendor in {city}.")
    if regular_from is not None:
        first = [vrows[vid] for vid, sl in regular.items() if sl and sl[0].start == regular_from]
        everyone = [vrows[vid] for vid, sl in regular.items() if sl]
        if regular_from <= from_:
            parts.append(f"Regular cover from {fmt(from_)}: {_names(everyone)}.")
        else:
            parts.append(f"No regular cover until {fmt(regular_from)} ({_names(first)}).")
        merged = _merge([s for sl in regular.values() for s in sl])
        for (_, end), (nxt, _) in zip(merged, merged[1:], strict=False):
            if nxt - end >= LONG_GAP:
                parts.append(f"No regular cover from {fmt(end)} until {fmt(nxt)}.")
        if merged and to - merged[-1][1] >= LONG_GAP:
            parts.append(f"No regular cover after {fmt(merged[-1][1])} in this period.")
    elif active:
        parts.append(f"No regular cover between {fmt(from_)} and {fmt(to)}.")
    early = [
        (vid, sl[0])
        for vid, sl in emergency.items()
        if sl and (regular_from is None or sl[0].start < regular_from)
    ]
    for vid, s in early:
        cost = f", {s.callout_eur:.0f} EUR call-out" if s.callout_eur is not None else ""
        lead = "Before that only" if regular_from is not None else "Only"
        parts.append(
            f"{lead} at the emergency rate: {vrows[vid]['name']} from {fmt(s.start)}{cost}."
        )
    idle = [v for v in active if not regular[v["id"]] and not emergency[v["id"]]]
    if idle:
        parts.append(f"{_names(idle)} has no hours in this period.")
    for v, codes in partial:
        parts.append(f"{v['name']} covers only postcodes {', '.join(codes)}.")
    for v in inactive:
        why = " (no contact details)" if not v["contacts"] else ""
        parts.append(f"{v['name']} is {v['status']}{why} and is never contacted.")
    return " ".join(parts)
