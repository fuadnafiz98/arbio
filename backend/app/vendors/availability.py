"""When a vendor can work (plan section 18).

Hours are stored per weekday in local time (Europe/Berlin; Vienna is the same zone).
Rows with ``worker_id`` NULL are the vendor's hours. Rows with a ``worker_id`` say on
which days that worker works: a worker is on duty on a day when one of their rows
matches the weekday and its ``valid_on`` range, during the vendor's hours of that day.
A vendor with active workers is free only while at least one of them is on duty and
not on time off. ``valid_on`` limits a row to a date range, ``vendor_time_off`` removes
periods, and ``lead_time_days`` (per trade) pushes the first possible start to the
start of the day that many days after now.

Availability in the store is a lead, not a booking: the vendor confirms by accepting.
"""

from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import sqlalchemy as sa

from app.db.models import tickets, vendor_hours, vendor_services, vendor_time_off, vendor_workers
from app.db.session import Row, Tx

LOCAL = ZoneInfo("Europe/Berlin")
LOOKAHEAD = timedelta(days=21)
BUSY_STATUSES = ("offered", "accepted")
_MIN = datetime.min.replace(tzinfo=UTC)
_MAX = datetime.max.replace(tzinfo=UTC)


@dataclass(frozen=True)
class Slot:
    """A stretch of time the vendor works, clipped to the asked range."""

    start: datetime
    end: datetime
    mode: str  # regular | emergency
    callout_eur: float | None
    price_note: str | None
    day: date


def local(dt: datetime) -> datetime:
    return dt.astimezone(LOCAL)


def fmt(dt: datetime | None) -> str:
    """``Sat 28 Nov 10:00`` in local time."""
    if dt is None:
        return "never"
    d = local(dt)
    return f"{d:%a} {d.day} {d:%b %H:%M}"


# --------------------------------------------------------------------------- pure helpers


def _in_range(rng: Any, value: Any) -> bool:
    """``value`` inside a Postgres range (None means unbounded)."""
    if rng is None:
        return True
    if getattr(rng, "empty", False):
        return False
    bounds = getattr(rng, "bounds", "[)") or "[)"
    lo, hi = rng.lower, rng.upper
    if lo is not None and (value < lo if bounds[0] == "[" else value <= lo):
        return False
    if hi is not None and (value > hi if bounds[1] == "]" else value >= hi):
        return False
    return True


def _period(rng: Any) -> tuple[datetime, datetime]:
    return (rng.lower or _MIN, rng.upper or _MAX)


def _row_end(day: date, start: datetime, to_time: time) -> datetime:
    if to_time >= time(23, 59):
        return datetime.combine(day + timedelta(days=1), time(0), LOCAL)
    end = datetime.combine(day, to_time, LOCAL)
    if end <= start:  # overnight
        end = datetime.combine(day + timedelta(days=1), to_time, LOCAL)
    return end


def slots_from_rows(rows: list[Row], start: datetime, end: datetime) -> list[Slot]:
    """Working stretches of weekly ``rows`` between ``start`` and ``end``."""
    if end <= start:
        return []
    out: list[Slot] = []
    day = local(start).date() - timedelta(days=1)
    last = local(end).date()
    while day <= last:
        weekday = day.isoweekday()
        for r in rows:
            if r["weekday"] != weekday or not _in_range(r["valid_on"], day):
                continue
            s = datetime.combine(day, r["from_time"], LOCAL)
            e = _row_end(day, s, r["to_time"])
            s, e = max(s, start), min(e, end)
            if s < e:
                callout = r["callout_eur"]
                out.append(
                    Slot(
                        s,
                        e,
                        r["mode"] or "regular",
                        float(callout) if callout is not None else None,
                        r["price_note"],
                        day,
                    )
                )
        day += timedelta(days=1)
    return _prefer_regular(sorted(out, key=lambda x: (x.start, x.mode != "regular")))


def _prefer_regular(slots: list[Slot]) -> list[Slot]:
    """Where a regular and an emergency row overlap, the regular one wins."""
    regular = [s for s in slots if s.mode == "regular"]
    other = [s for s in slots if s.mode != "regular"]
    if not regular or not other:
        return slots
    cut = subtract(other, [(s.start, s.end) for s in regular])
    return sorted(regular + cut, key=lambda x: x.start)


def subtract(slots: list[Slot], periods: list[tuple[datetime, datetime]]) -> list[Slot]:
    for lo, hi in periods:
        nxt: list[Slot] = []
        for s in slots:
            if hi <= s.start or lo >= s.end:
                nxt.append(s)
                continue
            if s.start < lo:
                nxt.append(replace(s, end=lo))
            if hi < s.end:
                nxt.append(replace(s, start=hi))
        slots = nxt
    return slots


def _union(pieces: list[Slot]) -> list[Slot]:
    """Merge overlapping pieces cut from the same slot."""
    merged: list[Slot] = []
    for p in sorted(pieces, key=lambda x: x.start):
        if merged and p.start <= merged[-1].end and p.mode == merged[-1].mode:
            if p.end > merged[-1].end:
                merged[-1] = replace(merged[-1], end=p.end)
        else:
            merged.append(p)
    return merged


def _works_on(days: list[Row], day: date) -> bool:
    return any(r["weekday"] == day.isoweekday() and _in_range(r["valid_on"], day) for r in days)


# --------------------------------------------------------------------------- reads


async def lead_time_days(tx: Tx, vendor_id: int, trade: str | None = None) -> int:
    where = [vendor_services.c.vendor_id == vendor_id]
    if trade:
        where.append(vendor_services.c.trade == trade)
    rows = await tx.all(tx.select(vendor_services, *where))
    if not rows:
        return 0
    return min(int(r["lead_time_days"] or 0) for r in rows)


def not_before(ref: datetime, lead_days: int) -> datetime:
    """The first moment work may start: now, or the start of the day ``lead_days`` later."""
    if lead_days <= 0:
        return ref
    return datetime.combine(local(ref).date() + timedelta(days=lead_days), time(0), LOCAL)


async def slots(
    tx: Tx,
    vendor_id: int,
    start: datetime,
    end: datetime,
    *,
    worker_id: int | None = None,
) -> list[Slot]:
    """Stretches between ``start`` and ``end`` when the vendor (or one worker) is on duty."""
    rows = await tx.all(tx.select(vendor_hours, vendor_hours.c.vendor_id == vendor_id))
    own = [r for r in rows if r["worker_id"] is None]
    by_worker: dict[int, list[Row]] = {}
    for r in rows:
        if r["worker_id"] is not None:
            by_worker.setdefault(r["worker_id"], []).append(r)
    offs = await tx.all(tx.select(vendor_time_off, vendor_time_off.c.vendor_id == vendor_id))
    vendor_off = [_period(o["period"]) for o in offs if o["worker_id"] is None]
    worker_off: dict[int, list[tuple[datetime, datetime]]] = {}
    for o in offs:
        if o["worker_id"] is not None:
            worker_off.setdefault(o["worker_id"], []).append(_period(o["period"]))

    base = subtract(slots_from_rows(own, start, end), vendor_off)
    if worker_id is not None:
        staff = [worker_id]
    else:
        workers = await tx.all(
            tx.select(
                vendor_workers,
                vendor_workers.c.vendor_id == vendor_id,
                vendor_workers.c.status == "active",
            )
        )
        staff = [w["id"] for w in workers]
        if not staff:
            return base
    out: list[Slot] = []
    for s in base:
        pieces: list[Slot] = []
        for wid in staff:
            days = by_worker.get(wid)
            if days is not None and not _works_on(days, s.day):
                continue
            pieces += subtract([s], worker_off.get(wid, []))
        out += _union(pieces)
    return sorted(out, key=lambda x: x.start)


async def time_off_overlaps(
    tx: Tx, vendor_id: int, start: datetime, end: datetime, worker_id: int | None = None
) -> bool:
    offs = await tx.all(tx.select(vendor_time_off, vendor_time_off.c.vendor_id == vendor_id))
    for o in offs:
        if worker_id is None and o["worker_id"] is not None:
            continue
        if worker_id is not None and o["worker_id"] not in (None, worker_id):
            continue
        lo, hi = _period(o["period"])
        if lo < end and start < hi:
            return True
    return False


async def open_jobs_in_window(
    tx: Tx, vendor_id: int, start: datetime, end: datetime, worker_id: int | None = None
) -> int:
    """Offered or accepted jobs planned (or due) inside the window."""
    at = sa.func.coalesce(tickets.c.planned_at, tickets.c.due_at)
    where = [
        tickets.c.owner_type == "vendor",
        tickets.c.owner_ref == str(vendor_id),
        tickets.c.status.in_(BUSY_STATUSES),
        at >= start,
        at < end,
    ]
    if worker_id is not None:
        where.append(sa.or_(tickets.c.worker_id.is_(None), tickets.c.worker_id == worker_id))
    return await tx.count(tickets, *where)


# --------------------------------------------------------------------------- contract


async def free_in_window(
    tx: Tx,
    vendor_id: int,
    window_from: datetime,
    window_to: datetime,
    worker_id: int | None = None,
    *,
    trade: str | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """How the vendor can serve the window.

    ``mode`` is ``regular`` when it works regular hours inside the window, ``emergency``
    when only emergency hours (with ``callout_eur`` and ``price_note``), ``later`` when
    its next time is after the window (``earliest`` is then that time), ``none`` when no
    hours are on file in the next three weeks. ``now`` is the reference for the lead
    time and defaults to ``window_from``.
    """
    lead = await lead_time_days(tx, vendor_id, trade)
    start_ok = not_before(now or window_from, lead)
    horizon = max(window_to, window_from) + LOOKAHEAD
    every = [
        replace(s, start=max(s.start, start_ok))
        for s in await slots(tx, vendor_id, window_from, horizon, worker_id=worker_id)
        if s.end > start_ok
    ]
    inside = [s for s in every if s.start < window_to]
    regular_in = [s for s in inside if s.mode == "regular"]
    emergency_in = [s for s in inside if s.mode != "regular"]
    next_regular = next((s.start for s in every if s.mode == "regular"), None)
    result: dict[str, Any] = {
        "mode": "none",
        "earliest": None,
        "until": None,
        "callout_eur": None,
        "price_note": None,
        "next_regular": next_regular,
        "lead_time_days": lead,
        "time_off": await time_off_overlaps(tx, vendor_id, window_from, window_to, worker_id),
    }
    if regular_in:
        first = regular_in[0]
        mode = "regular"
    elif emergency_in:
        first = emergency_in[0]
        mode = "emergency"
    elif every:
        first = every[0]
        mode = "later"
    else:
        return result
    result.update(
        mode=mode,
        earliest=local(first.start),
        until=local(min(first.end, window_to) if mode != "later" else first.end),
        callout_eur=first.callout_eur,
        price_note=first.price_note,
        next_regular=local(next_regular) if next_regular else None,
    )
    return result
