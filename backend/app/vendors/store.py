"""Reading and changing vendor records.

The vendor dashboard changes only hours, time off and capacity; trades, areas and
listed prices change through the admin directory. Pausing a vendor or a period of
time off hands the affected offers back to the agent: the ticket goes back to the
Property Management team of the flat's city with status ``open``, and a
``ticket_update`` event wakes every linked session.
"""

from datetime import UTC, date, datetime, time
from typing import Any

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import Range
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.db.models import (
    OPEN_TICKET_STATUSES,
    tickets,
    trades,
    units,
    vendor_areas,
    vendor_hours,
    vendor_preferences,
    vendor_services,
    vendor_time_off,
    vendor_workers,
    vendors,
)
from app.db.session import Row, Tx
from app.tickets.service import add_update, notify_sessions, transition
from app.vendors.match import norm_city
from app.vendors.stats import stats as vendor_stats

PM_TEAMS = {"berlin": "property_management_de", "wien": "property_management_at"}
DEFAULT_PM_TEAM = "property_management_de"
VENDOR_FIELDS = (
    "name",
    "legal_name",
    "internal",
    "languages",
    "contacts",
    "base_city",
    "base_lat",
    "base_lon",
    "max_parallel_jobs",
    "hours_text",
    "notes",
)

NOT_NULL_FIELDS = {"name", "internal", "languages", "contacts", "max_parallel_jobs"}


class StoreError(Exception):
    def __init__(self, status: int, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.details = details or {}


# --------------------------------------------------------------------------- teams


def pm_team_for_city(services: Any, city: str | None) -> str:
    policy = getattr(getattr(services, "permission", None), "policy", None) or {}
    by_city = {norm_city(k): v for k, v in (policy.get("pm_team_by_city") or {}).items()}
    key = norm_city(city)
    return by_city.get(key) or PM_TEAMS.get(key) or DEFAULT_PM_TEAM


async def pm_team_for_unit(tx: Tx, services: Any, unit_id: str | None) -> str:
    unit = await tx.get(units, unit_id) if unit_id else None
    return pm_team_for_city(services, unit["city"] if unit else None)


# --------------------------------------------------------------------------- hours


def _time(value: Any) -> time:
    if isinstance(value, time):
        return value
    return time.fromisoformat(str(value))


def _valid_on(value: Any) -> Range | None:
    if not value:
        return None
    if isinstance(value, Range):
        return value
    if isinstance(value, dict):
        lo, hi = value.get("from"), value.get("to")
    else:
        lo, hi = value[0], value[1]
    lo_d = lo if isinstance(lo, date) or lo is None else date.fromisoformat(str(lo))
    hi_d = hi if isinstance(hi, date) or hi is None else date.fromisoformat(str(hi))
    return Range(lo_d, hi_d, bounds="[)")


def hour_rows(vendor_id: int, worker_id: int | None, hours: list[dict]) -> list[dict]:
    """Rows for ``vendor_hours`` from ``{"weekday"|"weekdays", "from", "to", ...}``."""
    out = []
    for h in hours:
        days = h.get("weekdays") or ([h["weekday"]] if h.get("weekday") is not None else [])
        for day in days:
            out.append(
                {
                    "vendor_id": vendor_id,
                    "worker_id": worker_id,
                    "weekday": int(day),
                    "from_time": _time(h.get("from") or h.get("from_time")),
                    "to_time": _time(h.get("to") or h.get("to_time")),
                    "mode": h.get("mode") or "regular",
                    "callout_eur": h.get("callout_eur"),
                    "price_note": h.get("price_note"),
                    "valid_on": _valid_on(h.get("valid_on")),
                }
            )
    return out


def hours_out(rows: list[Row]) -> list[dict]:
    return [
        {
            "id": r["id"],
            "weekday": r["weekday"],
            "from": r["from_time"].strftime("%H:%M"),
            "to": r["to_time"].strftime("%H:%M"),
            "mode": r["mode"],
            "callout_eur": float(r["callout_eur"]) if r["callout_eur"] is not None else None,
            "price_note": r["price_note"],
            "valid_on": {"from": r["valid_on"].lower, "to": r["valid_on"].upper}
            if r["valid_on"] is not None
            else None,
        }
        for r in sorted(rows, key=lambda r: (r["weekday"], r["from_time"]))
    ]


async def replace_hours(
    tx: Tx, vendor_id: int, hours: list[dict], *, worker_id: int | None = None
) -> None:
    where = [vendor_hours.c.vendor_id == vendor_id]
    where.append(
        vendor_hours.c.worker_id.is_(None)
        if worker_id is None
        else vendor_hours.c.worker_id == worker_id
    )
    await tx.execute(tx.delete(vendor_hours, *where))
    await tx.insert_many(vendor_hours, hour_rows(vendor_id, worker_id, hours))


def check_listed_prices(current: list[Row], hours: list[dict]) -> list[dict]:
    """A vendor may change its hours, not its listed prices.

    A missing ``callout_eur`` takes the listed one for that mode; a different one is
    refused.
    """
    listed: dict[str, set[float]] = {}
    for r in current:
        if r["callout_eur"] is not None:
            listed.setdefault(r["mode"], set()).add(float(r["callout_eur"]))
    out = []
    for h in hours:
        mode = h.get("mode") or "regular"
        have = listed.get(mode, set())
        callout = h.get("callout_eur")
        if callout is None:
            callout = min(have) if have else None
        elif float(callout) not in have:
            raise StoreError(
                403,
                "price_change_needs_admin",
                "Listed prices change only through an admin",
                {"mode": mode, "listed_callout_eur": sorted(have)},
            )
        out.append({**h, "callout_eur": callout})
    return out


# --------------------------------------------------------------------------- reads


async def _children(tx: Tx, table: sa.Table, ids: list[int]) -> dict[int, list[Row]]:
    out: dict[int, list[Row]] = {i: [] for i in ids}
    if ids:
        for r in await tx.all(tx.select(table, table.c.vendor_id.in_(ids)).order_by(table.c.id)):
            out.setdefault(r["vendor_id"], []).append(r)
    return out


def _workers_out(workers: list[Row], hours: list[Row]) -> list[dict]:
    out = []
    for w in workers:
        mine = [h for h in hours if h["worker_id"] == w["id"]]
        out.append(
            {
                "id": w["id"],
                "name": w["name"],
                "languages": list(w["languages"] or []),
                "status": w["status"],
                "skills": list(w["skills"]),
                "base_lat": w["base_lat"],
                "base_lon": w["base_lon"],
                "weekdays": sorted({h["weekday"] for h in mine if h["valid_on"] is None}),
                "dated_days": [
                    {
                        "weekday": h["weekday"],
                        "valid_on": {"from": h["valid_on"].lower, "to": h["valid_on"].upper},
                    }
                    for h in mine
                    if h["valid_on"] is not None
                ],
            }
        )
    return out


def time_off_out(rows: list[Row]) -> list[dict]:
    return [
        {
            "id": r["id"],
            "worker_id": r["worker_id"],
            "from": r["period"].lower,
            "to": r["period"].upper,
            "reason": r["reason"],
            "set_by": r["set_by"],
        }
        for r in sorted(rows, key=lambda r: r["period"].lower or datetime.min.replace(tzinfo=UTC))
    ]


async def list_vendors(
    tx: Tx,
    *,
    trade: str | None = None,
    city: str | None = None,
    status: str | None = None,
    internal: bool | None = None,
    q: str | None = None,
) -> list[dict]:
    where = []
    if status:
        where.append(vendors.c.status.in_(status.split(",")))
    if internal is not None:
        where.append(vendors.c.internal.is_(internal))
    if q:
        like = f"%{q}%"
        where.append(
            sa.or_(
                vendors.c.name.ilike(like),
                vendors.c.legal_name.ilike(like),
                vendors.c.notes.ilike(like),
            )
        )
    rows = await tx.all(tx.select(vendors, *where).order_by(vendors.c.name))
    ids = [r["id"] for r in rows]
    svc = await _children(tx, vendor_services, ids)
    areas = await _children(tx, vendor_areas, ids)
    out = []
    for v in rows:
        v_trades = sorted({s["trade"] for s in svc[v["id"]]})
        v_cities = sorted({a["city"] for a in areas[v["id"]]})
        if trade and trade not in v_trades:
            continue
        if city and norm_city(city) not in {norm_city(c) for c in v_cities}:
            continue
        st = await vendor_stats(tx, v["id"])
        out.append(
            {
                "id": v["id"],
                "name": v["name"],
                "internal": v["internal"],
                "status": v["status"],
                "trades": v_trades,
                "cities": v_cities,
                "languages": list(v["languages"] or []),
                "open_jobs": st.pop("open_jobs"),
                "stats": st,
            }
        )
    return out


async def record(tx: Tx, vendor_id: int, now: datetime) -> dict | None:
    """The full record for the admin directory."""
    v = await tx.get(vendors, vendor_id)
    if v is None:
        return None
    base = await profile(tx, vendor_id, now, vendor=v)
    prefs = await tx.all(
        tx.select(vendor_preferences, vendor_preferences.c.vendor_id == vendor_id).order_by(
            vendor_preferences.c.id
        )
    )
    recent = await tx.all(
        tx.select(tickets, tickets.c.owner_type == "vendor", tickets.c.owner_ref == str(vendor_id))
        .order_by(tickets.c.updated_at.desc())
        .limit(20)
    )
    unit_names = await _unit_names(tx, [t["unit_id"] for t in recent])
    st = await vendor_stats(tx, vendor_id)
    return {
        **base,
        "legal_name": v["legal_name"],
        "status": v["status"],
        "internal": v["internal"],
        "contacts": v["contacts"] or [],
        "base_city": v["base_city"],
        "base_lat": v["base_lat"],
        "base_lon": v["base_lon"],
        "notes": v["notes"],
        "pack_ref": v["pack_ref"],
        "source": v["source"],
        "services": base["trades"],
        "preferences": [preference_out(p) for p in prefs],
        "open_jobs": st.pop("open_jobs"),
        "stats": st,
        "recent_tickets": [
            {
                "id": t["id"],
                "title": t["title"],
                "trade": t["trade"],
                "unit_id": t["unit_id"],
                "unit_name": unit_names.get(t["unit_id"]),
                "status": t["status"],
                "planned_at": t["planned_at"],
                "updated_at": t["updated_at"],
            }
            for t in recent
        ],
    }


async def profile(tx: Tx, vendor_id: int, now: datetime, *, vendor: Row | None = None) -> dict:
    """What the vendor sees of itself (``GET /vendor/profile``)."""
    v = vendor or await tx.get(vendors, vendor_id)
    if v is None:
        raise StoreError(404, "not_found", "No such vendor")
    svc = (await _children(tx, vendor_services, [vendor_id]))[vendor_id]
    areas = (await _children(tx, vendor_areas, [vendor_id]))[vendor_id]
    hours = (await _children(tx, vendor_hours, [vendor_id]))[vendor_id]
    workers = (await _children(tx, vendor_workers, [vendor_id]))[vendor_id]
    offs = await tx.all(
        tx.select(
            vendor_time_off,
            vendor_time_off.c.vendor_id == vendor_id,
            sa.or_(
                sa.func.upper(vendor_time_off.c.period).is_(None),
                sa.func.upper(vendor_time_off.c.period) > now,
            ),
        )
    )
    return {
        "id": v["id"],
        "name": v["name"],
        "trades": [
            {
                "trade": s["trade"],
                "skills": list(s["skills"] or []),
                "lead_time_days": s["lead_time_days"],
                "notes": s["notes"],
            }
            for s in svc
        ],
        "areas": [{"city": a["city"], "postcodes": a["postcodes"]} for a in areas],
        "hours": hours_out([h for h in hours if h["worker_id"] is None]),
        "hours_text": v["hours_text"],
        "time_off": time_off_out(offs),
        "workers": _workers_out(workers, hours),
        "languages": list(v["languages"] or []),
        "max_parallel_jobs": v["max_parallel_jobs"],
    }


async def _unit_names(tx: Tx, unit_ids: list[str | None]) -> dict[str, str]:
    ids = sorted({u for u in unit_ids if u})
    if not ids:
        return {}
    rows = await tx.all(tx.select(units, units.c.resource_id.in_(ids)))
    return {r["resource_id"]: r["name"] for r in rows}


# --------------------------------------------------------------------------- changes


async def unknown_trades(tx: Tx, slugs: list[str]) -> list[str]:
    known = set(await tx.scalars(tx.select_cols(trades, trades.c.slug)))
    return sorted(set(slugs) - known)


async def _replace_children(tx: Tx, vendor_id: int, body: dict) -> None:
    if body.get("services") is not None:
        await tx.execute(tx.delete(vendor_services, vendor_services.c.vendor_id == vendor_id))
        await tx.insert_many(
            vendor_services,
            [
                {
                    "vendor_id": vendor_id,
                    "trade": s["trade"],
                    "skills": s.get("skills") or [],
                    "lead_time_days": s.get("lead_time_days") or 0,
                    "notes": s.get("notes"),
                }
                for s in body["services"]
            ],
        )
    if body.get("areas") is not None:
        await tx.execute(tx.delete(vendor_areas, vendor_areas.c.vendor_id == vendor_id))
        await tx.insert_many(
            vendor_areas,
            [
                {"vendor_id": vendor_id, "city": a["city"], "postcodes": a.get("postcodes")}
                for a in body["areas"]
            ],
        )
    if body.get("hours") is not None:
        await replace_hours(tx, vendor_id, body["hours"])
    if body.get("workers") is not None:
        await _upsert_workers(tx, vendor_id, body["workers"])


async def _upsert_workers(tx: Tx, vendor_id: int, workers: list[dict]) -> None:
    """Listed workers are created or updated; workers not listed become inactive."""
    existing = {
        w["id"]: w
        for w in await tx.all(tx.select(vendor_workers, vendor_workers.c.vendor_id == vendor_id))
    }
    own_hours = await tx.all(
        tx.select(
            vendor_hours, vendor_hours.c.vendor_id == vendor_id, vendor_hours.c.worker_id.is_(None)
        )
    )
    kept: set[int] = set()
    for w in workers:
        values = {
            "name": w["name"],
            "languages": w.get("languages") or [],
            "status": w.get("status") or "active",
        }
        values.update({key: w[key] for key in ("skills", "base_lat", "base_lon") if key in w})
        if w.get("id") in existing:
            row = await tx.set(vendor_workers, w["id"], **values)
        else:
            row = await tx.insert(
                vendor_workers, {**values, "vendor_id": vendor_id, "pack_ref": w.get("pack_ref")}
            )
        assert row is not None
        kept.add(row["id"])
        if w.get("weekdays") is not None:
            # A worker's own days, inside the vendor's hours (as in the seed).
            days = set(w["weekdays"])
            mine = [
                {
                    "weekday": h["weekday"],
                    "from": h["from_time"],
                    "to": h["to_time"],
                    "mode": h["mode"],
                    "callout_eur": h["callout_eur"],
                    "price_note": h["price_note"],
                    "valid_on": h["valid_on"],
                }
                for h in own_hours
                if h["weekday"] in days
            ]
            await replace_hours(tx, vendor_id, mine, worker_id=row["id"])
    for wid in set(existing) - kept:
        await tx.set(vendor_workers, wid, status="inactive")


async def create_vendor(
    tx: Tx, body: dict, *, source: str = "admin", status: str = "active"
) -> Row:
    """A new vendor. ``propose_vendor`` (the agent) creates one with status ``candidate``."""
    values = {k: body[k] for k in VENDOR_FIELDS if body.get(k) is not None}
    row = await tx.insert(vendors, {**values, "status": status, "source": source})
    await _replace_children(tx, row["id"], body)
    return row


async def update_vendor(tx: Tx, vendor_id: int, body: dict) -> Row:
    values = {
        k: body[k]
        for k in VENDOR_FIELDS
        if k in body and (body[k] is not None or k not in NOT_NULL_FIELDS)
    }
    row = await tx.set(vendors, vendor_id, **values) if values else await tx.get(vendors, vendor_id)
    if row is None:
        raise StoreError(404, "not_found", "No such vendor")
    await _replace_children(tx, vendor_id, body)
    return row


async def set_status(
    tx: Tx, services: Any, vendor_id: int, status: str, *, by: str, reason: str | None
) -> tuple[Row, list[int]]:
    v = await tx.get(vendors, vendor_id)
    if v is None:
        raise StoreError(404, "not_found", "No such vendor")
    if status == "active" and not v["internal"] and not (v["contacts"] or []):
        raise StoreError(409, "no_contact", "Add contact details before the vendor is made active")
    row = await tx.set(vendors, vendor_id, status=status)
    assert row is not None
    handed: list[int] = []
    if status == "paused":
        handed = await hand_back(
            tx, services, vendor_id, by=by, reason=reason or "vendor paused", statuses=("offered",)
        )
    return row, handed


async def hand_back(
    tx: Tx,
    services: Any,
    vendor_id: int,
    *,
    by: str,
    reason: str,
    statuses: tuple[str, ...] = ("offered",),
    period: tuple[datetime, datetime] | None = None,
    worker_id: int | None = None,
) -> list[int]:
    """Give the vendor's tickets back to Property Management so the agent re-plans."""
    where = [
        tickets.c.owner_type == "vendor",
        tickets.c.owner_ref == str(vendor_id),
        tickets.c.status.in_(statuses),
    ]
    from app.db.models import planning_work

    where.append(
        ~tx.select_cols(planning_work, planning_work.c.ticket_id)
        .where(planning_work.c.ticket_id == tickets.c.id)
        .exists()
    )
    if worker_id is not None:
        where.append(tickets.c.worker_id == worker_id)
    rows = await tx.all(tx.select(tickets, *where).order_by(tickets.c.id).with_for_update())
    now = services.now()
    out = []
    for t in rows:
        if period is not None:
            at = t["planned_at"] or t["due_at"] or t["answer_by"]
            if at is None or not (period[0] <= at < period[1]):
                continue
        team = await pm_team_for_unit(tx, services, t["unit_id"])
        row = await transition(
            tx,
            services,
            t,
            "open",
            by=by,
            owner_type="team",
            owner_ref=team,
            worker_id=None,
            accepted_by=None,
            accepted_at=None,
        )
        await add_update(
            tx,
            t["id"],
            by=by,
            kind="change",
            body={"outcome": "handed_back", "vendor_id": vendor_id, "reason": reason},
            at=now,
        )
        await notify_sessions(
            tx,
            services,
            row,
            "handed_back",
            by=by,
            extra={"vendor_id": vendor_id, "reason": reason},
        )
        out.append(t["id"])
    return out


async def add_time_off(
    tx: Tx,
    services: Any,
    vendor_id: int,
    start: datetime,
    end: datetime,
    *,
    worker_id: int | None,
    reason: str | None,
    set_by: str,
) -> tuple[Row, list[int]]:
    if end <= start:
        raise StoreError(422, "bad_period", "'to' must be after 'from'")
    if worker_id is not None:
        w = await tx.get(vendor_workers, worker_id)
        if w is None or w["vendor_id"] != vendor_id:
            raise StoreError(404, "not_found", "No such worker")
    row = await tx.insert(
        vendor_time_off,
        {
            "vendor_id": vendor_id,
            "worker_id": worker_id,
            "period": Range(start, end, bounds="[)"),
            "reason": reason,
            "set_by": set_by,
        },
    )
    handed = await hand_back(
        tx,
        services,
        vendor_id,
        by=set_by,
        reason=f"time off: {reason}" if reason else "time off",
        statuses=("offered", "accepted"),
        period=(start, end),
        worker_id=worker_id,
    )
    return row, handed


async def delete_time_off(tx: Tx, vendor_id: int, time_off_id: int) -> bool:
    res = await tx.execute(
        tx.delete(
            vendor_time_off,
            vendor_time_off.c.id == time_off_id,
            vendor_time_off.c.vendor_id == vendor_id,
        )
    )
    return bool(res.rowcount)


async def set_preference(tx: Tx, body: dict, *, by: str) -> Row:
    values = {
        "scope_type": body["scope_type"],
        "scope_id": body["scope_id"],
        "trade": body["trade"],
        "vendor_id": body["vendor_id"],
        "kind": body["kind"],
        "reason": body.get("reason"),
        "set_by": by,
    }
    stmt = (
        pg_insert(vendor_preferences)
        .values(organisation_id=tx.org, **values)
        .on_conflict_do_update(
            constraint="uq_vendor_prefs",
            set_={"kind": values["kind"], "reason": values["reason"], "set_by": by},
        )
        .returning(vendor_preferences)
    )
    return await tx.one(stmt)


def preference_out(row: Row) -> dict:
    return {k: row[k] for k in row.keys() if k != "organisation_id"}


async def list_trades(tx: Tx) -> list[Row]:
    return await tx.all(tx.select(trades).order_by(trades.c.slug))


async def add_trade(tx: Tx, slug: str, title: str) -> Row:
    if await tx.get(trades, slug, "slug"):
        raise StoreError(409, "trade_exists", f"Trade {slug} exists")
    return await tx.insert(trades, {"slug": slug, "title": title})


async def open_ticket_count(tx: Tx, vendor_id: int) -> int:
    return await tx.count(
        tickets,
        tickets.c.owner_type == "vendor",
        tickets.c.owner_ref == str(vendor_id),
        tickets.c.status.in_(OPEN_TICKET_STATUSES),
    )
