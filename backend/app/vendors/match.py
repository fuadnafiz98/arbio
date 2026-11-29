"""Which vendors may get a job, ranked.

Code filters and ranks; the model chooses and gives its reason. Hard filters: the
vendor is ``active``, does the trade, covers the flat's city (and postcode, when the
area lists postcodes) and has not been excluded from this ticket. Everything else is
ranking: free in regular hours in the window (strongest), only at the emergency rate
or only later (lower), time off and capacity, preferences, history in this flat or
building, internal before outside when the skills fit, reliability, distance and
language. A missing skill lowers the rank; it filters nothing.

Design note: eligibility is decided by the hard filters in code, and the model only picks
among the ranked candidates and gives its reason, so the choice can be explained to the
person reviewing it. The ranking weights are hand-set, not learned from outcomes.
"""

import math
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any

import sqlalchemy as sa

from app.db.models import (
    properties,
    tickets,
    units,
    vendor_areas,
    vendor_preferences,
    vendor_services,
    vendors,
)
from app.db.session import Row, Tx
from app.vendors.availability import fmt, free_in_window, local, open_jobs_in_window
from app.vendors.stats import stats as vendor_stats

BRIEF_LANGUAGES = {"de", "en"}
CITY_ALIASES = {"vienna": "wien", "wien": "wien", "berlin": "berlin"}
SCOPE_ORDER = ("unit", "building", "property", "city")
SCOPE_WORDS = {"unit": "flat", "building": "building", "property": "property", "city": "city"}

BASE = {"regular": 0.55, "emergency": 0.25, "later": 0.10, "none": 0.0}


class UnknownUnit(LookupError):
    pass


def _json(value: Any) -> Any:
    """JSON-safe output: times as local ISO 8601 with offset, money as floats."""
    if isinstance(value, dict):
        return {k: _json(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_json(v) for v in value]
    if isinstance(value, datetime):
        return local(value).isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    return value


@dataclass
class Place:
    unit_id: str
    unit_name: str
    city: str | None
    postcode: str | None
    lat: float | None
    lon: float | None
    building_id: str | None
    property_id: str | None
    city_id: str | None


def norm_city(city: str | None) -> str:
    c = (city or "").strip().lower()
    return CITY_ALIASES.get(c, c)


async def place_of(tx: Tx, unit_id: str) -> Place | None:
    unit = await tx.get(units, unit_id)
    if unit is None:
        return None
    prop = await tx.get(properties, unit["property_id"]) if unit["property_id"] else None
    return Place(
        unit_id=unit_id,
        unit_name=unit["name"],
        city=unit["city"] or (prop["city"] if prop else None),
        postcode=prop["postcode"] if prop else None,
        lat=prop["lat"] if prop else None,
        lon=prop["lon"] if prop else None,
        building_id=unit["building_id"],
        property_id=unit["property_id"],
        city_id=unit["city_id"],
    )


def area_covers(area: Row | dict, city: str | None, postcode: str | None) -> bool:
    if norm_city(area["city"]) != norm_city(city) or not city:
        return False
    codes = area["postcodes"]
    if not codes:
        return True
    return bool(postcode) and any(postcode.startswith(str(c)) for c in codes)


def covers(areas: list[Row], place: Place) -> bool:
    return any(area_covers(a, place.city, place.postcode) for a in areas)


def distance_km(a: tuple[float | None, float | None], b: tuple[float | None, float | None]):
    if None in a or None in b:
        return None
    lat1, lon1, lat2, lon2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    )
    return round(2 * 6371 * math.asin(math.sqrt(h)), 1)


async def vendor_problems(tx: Tx, vendor_id: int, trade: str, unit_id: str) -> list[str]:
    """``[]`` when the vendor may get this job (vendor checks)."""
    vendor = await tx.get(vendors, vendor_id)
    if vendor is None:
        return ["not_found"]
    problems = []
    if vendor["status"] != "active":
        problems.append("not_active")
    does = await tx.count(
        vendor_services, vendor_services.c.vendor_id == vendor_id, vendor_services.c.trade == trade
    )
    if not does:
        problems.append("no_trade")
    place = await place_of(tx, unit_id)
    if place is None:
        problems.append("unknown_unit")
    else:
        areas = await tx.all(tx.select(vendor_areas, vendor_areas.c.vendor_id == vendor_id))
        if not covers(areas, place):
            problems.append("outside_area")
    return problems


async def _preferences(tx: Tx, trade: str, place: Place, ids: list[int]) -> dict[int, Row]:
    scopes = [
        ("unit", place.unit_id),
        ("building", place.building_id),
        ("property", place.property_id),
        ("city", place.city),
        ("city", place.city_id),
    ]
    pairs = [
        sa.and_(vendor_preferences.c.scope_type == t, vendor_preferences.c.scope_id == i)
        for t, i in scopes
        if i
    ]
    rows = await tx.all(
        tx.select(
            vendor_preferences,
            vendor_preferences.c.trade == trade,
            vendor_preferences.c.vendor_id.in_(ids),
            sa.or_(*pairs),
        )
    )
    best: dict[int, Row] = {}
    for r in sorted(rows, key=lambda r: SCOPE_ORDER.index(r["scope_type"])):
        best.setdefault(r["vendor_id"], r)
    return best


async def _history(tx: Tx, place: Place, ids: list[int]) -> dict[int, dict[str, Any]]:
    """Proven jobs in this flat and in this building, per vendor."""
    building_units: set[str] = set()
    if place.building_id:
        building_units = set(
            await tx.scalars(
                tx.select_cols(units, units.c.resource_id).where(
                    units.c.building_id == place.building_id
                )
            )
        )
    rows = await tx.all(
        tx.select(
            tickets,
            tickets.c.owner_type == "vendor",
            tickets.c.owner_ref.in_([str(i) for i in ids]),
            tickets.c.status == "proven",
            tickets.c.unit_id.in_(building_units | {place.unit_id}),
        )
    )
    out: dict[int, dict[str, Any]] = {
        i: {"in_this_unit": 0, "last_in_this_unit": None, "last_title": None, "in_building": 0}
        for i in ids
    }
    for r in rows:
        h = out[int(r["owner_ref"])]
        if r["unit_id"] == place.unit_id:
            h["in_this_unit"] += 1
            finished = _finished(r)
            if finished and (h["last_in_this_unit"] is None or finished > h["last_in_this_unit"]):
                h["last_in_this_unit"] = finished
                h["last_title"] = r["title"]
        else:
            h["in_building"] += 1
    return out


def _finished(r: Row) -> datetime | None:
    raw = (r["result"] or {}).get("finished_at") if isinstance(r["result"], dict) else None
    if raw:
        try:
            return datetime.fromisoformat(raw)
        except ValueError:
            pass
    return r["updated_at"]


def _skills_of(services: list[Row]) -> set[str]:
    return {s for row in services for s in (row["skills"] or [])}


async def find_vendors(
    tx: Tx,
    services: Any,
    *,
    trade: str,
    skills: list[str],
    unit_id: str,
    window_from: datetime,
    window_to: datetime,
    exclude_vendor_ids: list[int] | None = None,
) -> dict[str, Any]:
    """Ranked candidates and coverage gaps, JSON-safe."""
    place = await place_of(tx, unit_id)
    if place is None:
        raise UnknownUnit(unit_id)
    skills = [s for s in (skills or []) if s]
    excluded = {int(i) for i in exclude_vendor_ids or []}
    svc_rows = await tx.all(tx.select(vendor_services, vendor_services.c.trade == trade))
    svc_by_vendor: dict[int, list[Row]] = {}
    for s in svc_rows:
        svc_by_vendor.setdefault(s["vendor_id"], []).append(s)
    ids = sorted(svc_by_vendor)
    vrows = await tx.all(tx.select(vendors, vendors.c.id.in_(ids))) if ids else []
    area_rows = (
        await tx.all(tx.select(vendor_areas, vendor_areas.c.vendor_id.in_(ids))) if ids else []
    )
    areas: dict[int, list[Row]] = {}
    for a in area_rows:
        areas.setdefault(a["vendor_id"], []).append(a)

    in_area = [v for v in vrows if covers(areas.get(v["id"], []), place)]
    eligible = [v for v in in_area if v["status"] == "active" and v["id"] not in excluded]
    gaps: list[dict[str, Any]] = []
    if not eligible:
        gaps.append(_gap(trade, place, vrows, in_area, excluded))
        return _json({"candidates": [], "gaps": gaps})

    eligible_ids = [v["id"] for v in eligible]
    prefs = await _preferences(tx, trade, place, eligible_ids)
    history = await _history(tx, place, eligible_ids)
    now = services.now()
    candidates = []
    for v in eligible:
        vid = v["id"]
        avail = await free_in_window(tx, vid, window_from, window_to, trade=trade, now=now)
        jobs = await open_jobs_in_window(tx, vid, window_from, window_to)
        st = await vendor_stats(tx, vid)
        have = _skills_of(svc_by_vendor[vid])
        candidates.append(
            _candidate(
                v, place, avail, jobs, st, history[vid], prefs.get(vid), skills, have, window_from
            )
        )
    candidates.sort(key=lambda c: (-c["_raw"], not c["internal"], c["name"]))
    for c in candidates:
        c.pop("_raw")

    if skills:
        with_all = [v for v in eligible if set(skills) <= _skills_of(svc_by_vendor[v["id"]])]
        if not with_all:
            listed = set().union(*(_skills_of(svc_by_vendor[v["id"]]) for v in eligible))
            missing = sorted(set(skills) - listed) or sorted(skills)
            gaps.append(
                {
                    "trade": trade,
                    "city": place.city,
                    "skills": missing,
                    "reason": "no active vendor lists the skill",
                    "detail": f"No active {trade} vendor in {place.city} lists "
                    f"{', '.join(missing)}; the candidates are ranked without it.",
                }
            )
    return _json({"candidates": candidates, "gaps": gaps})


def _gap(
    trade: str, place: Place, vrows: list[Row], in_area: list[Row], excluded: set[int]
) -> dict[str, Any]:
    if not vrows:
        detail = f"No vendor on file for {trade} in any city."
    elif not in_area:
        cities = sorted({v["base_city"] or "?" for v in vrows})
        detail = f"No vendor for {trade} covers {place.city} (only {', '.join(cities)})."
    else:
        inactive = [v for v in in_area if v["status"] != "active"]
        declined = [v for v in in_area if v["status"] == "active" and v["id"] in excluded]
        parts = []
        if inactive:
            parts.append(
                "; ".join(f"{v['name']} is {v['status']}" for v in inactive)
                + " and is never contacted"
            )
        if declined:
            parts.append(
                ", ".join(v["name"] for v in declined) + " already declined or was excluded"
            )
        detail = f"No active {trade} vendor left in {place.city}: " + "; ".join(parts) + "."
    return {"trade": trade, "city": place.city, "reason": "no active vendor", "detail": detail}


def _candidate(
    v: Row,
    place: Place,
    avail: dict[str, Any],
    jobs: int,
    st: dict[str, Any],
    hist: dict[str, Any],
    pref: Row | None,
    skills: list[str],
    have: set[str],
    window_from: datetime,
) -> dict[str, Any]:
    reasons: list[str] = []
    mode = avail["mode"]
    raw = BASE[mode]

    # Availability.
    if mode == "regular":
        note = f" ({avail['price_note']})" if avail["price_note"] else ""
        reasons.append(f"free in regular hours from {fmt(avail['earliest'])}{note}")
    elif mode == "emergency":
        cost = (
            f"{avail['callout_eur']:.0f} EUR call-out"
            if avail["callout_eur"] is not None
            else "emergency rate"
        )
        reasons.append(
            f"in the window only at the emergency rate ({cost}) from {fmt(avail['earliest'])}"
        )
        if avail["next_regular"]:
            reasons.append(f"next regular time {fmt(avail['next_regular'])}")
    elif mode == "later":
        reasons.append(f"not free in the window; next free {fmt(avail['earliest'])}")
        if avail["lead_time_days"]:
            reasons.append(f"needs {avail['lead_time_days']} days' notice")
        days = (avail["earliest"] - window_from).days
        raw -= min(max(days, 0) * 0.01, 0.05)
    else:
        reasons.append("no working hours on file")
    if avail["time_off"]:
        raw -= 0.08
        reasons.append("has time off during the window")

    # Capacity.
    limit = v["max_parallel_jobs"] or 1
    if jobs >= limit:
        raw -= 0.2
        reasons.append(f"already has {jobs} job(s) in the window (takes {limit} at once)")
    elif jobs:
        raw -= 0.02 * jobs
        reasons.append(f"has {jobs} other job(s) in the window")

    # Skills.
    wanted = set(skills)
    missing = sorted(wanted - have)
    fits = not missing
    if wanted:
        raw += 0.1 * (len(wanted) - len(missing)) / len(wanted)
        if fits:
            reasons.append(f"does {', '.join(sorted(wanted))}")
        else:
            reasons.append(f"does not list {', '.join(missing)}")

    # Preference.
    preference = pref["kind"] if pref else None
    if pref:
        where = SCOPE_WORDS.get(pref["scope_type"], pref["scope_type"])
        why = f": {pref['reason']}" if pref["reason"] else ""
        if pref["kind"] == "avoid":
            raw -= 0.5
            reasons.append(f"marked to avoid for this {where}{why}")
        else:
            raw += 0.12 if pref["scope_type"] in ("unit", "building") else 0.1
            reasons.append(f"preferred for this {where}{why}")

    # History in this flat or building.
    if hist["in_this_unit"]:
        raw += 0.06
        last = hist["last_in_this_unit"]
        when = f" on {local(last).day} {local(last):%B}" if last else ""
        reasons.append(f"worked in this flat{when}: {hist['last_title']}")
    elif hist["in_building"]:
        raw += 0.03
        reasons.append("has worked in this building before")

    # Internal before outside, when the skills fit.
    if v["internal"] and fits:
        raw += 0.05
        reasons.append("Arbio's own team")

    # Reliability.
    total = st["jobs_done"] + st["declined"] + st["unanswered"]
    if total:
        raw -= 0.15 * st["declined"] / total + 0.15 * st["unanswered"] / total
    if st["jobs_done"]:
        raw -= 0.05 * st["reopened"] / st["jobs_done"]
    if st["declined"]:
        reasons.append(f"declined {st['declined']} of {total} offers")
    if st["unanswered"]:
        reasons.append(f"left {st['unanswered']} offer(s) unanswered")
    if st["reopened"]:
        reasons.append(f"{st['reopened']} job(s) reopened")

    # Distance.
    km = distance_km((place.lat, place.lon), (v["base_lat"], v["base_lon"]))
    if km is not None:
        raw -= min(km / 200, 0.05)

    # Language.
    langs = list(v["languages"] or [])
    if BRIEF_LANGUAGES & set(langs):
        raw += 0.02
    else:
        raw -= 0.05
        reasons.append(f"speaks only {', '.join(langs) or 'unknown languages'}")

    last_in_unit = hist["last_in_this_unit"]
    return {
        "vendor_id": v["id"],
        "name": v["name"],
        "internal": v["internal"],
        "covers_area": True,
        "distance_km": km,
        "availability": {
            "mode": mode,
            "earliest": avail["earliest"],
            "until": avail["until"],
            "callout_eur": avail["callout_eur"],
            "price_note": avail["price_note"],
            "next_regular": avail["next_regular"],
            "lead_time_days": avail["lead_time_days"],
            "time_off": avail["time_off"],
        },
        "open_jobs_in_window": jobs,
        "max_parallel_jobs": limit,
        "languages": langs,
        "skills": sorted(have),
        "history": {
            "jobs_done": st["jobs_done"],
            "in_this_unit": hist["in_this_unit"],
            "last_in_this_unit": local(last_in_unit).date() if last_in_unit else None,
            "in_this_building": hist["in_building"],
            "declined": st["declined"],
            "unanswered": st["unanswered"],
            "reopened": st["reopened"],
            "median_minutes_to_accept": st["median_minutes_to_accept"],
        },
        "preference": preference,
        "score": round(max(0.0, min(1.0, raw)), 2),
        "reasons": reasons,
        "_raw": raw,
    }
