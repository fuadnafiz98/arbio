"""Shared plumbing for the scheduler's checks (plan section 21).

A check only writes ``findings`` (and, for the device check, ``reports``) and emits
events; it never acts. Each finding has a unique ``dedupe_key``, so a re-run finds the
row already there and emits nothing twice.
"""

from collections.abc import Iterable
from datetime import date, datetime, time, timedelta
from typing import Any

from sqlalchemy.dialects.postgresql import insert

from app.db.models import findings, reservations, units
from app.db.session import Row, Tx
from app.events.envelope import internal
from app.events.queue import enqueue
from app.timeutil import DEFAULT_ZONE as BERLIN

LIVE = ("booked", "confirmed", "pre_checkin", "during_stay")
DEFAULT_CHECK_IN = time(15, 0)
DEFAULT_CHECK_OUT = time(11, 0)


def local_date(at: datetime) -> date:
    return at.astimezone(BERLIN).date()


def iso(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.astimezone(BERLIN).isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return str(value)


def _clock(value: str | None, default: time) -> time:
    try:
        return time.fromisoformat(value) if value else default
    except ValueError:
        return default


def arrival_at(rsv: Row) -> datetime:
    approved = rsv["approved_checkin_at"] if "approved_checkin_at" in rsv else None
    if approved is not None:
        return approved.astimezone(BERLIN)
    return datetime.combine(
        rsv["arrival_date"], _clock(rsv["check_in_time"], DEFAULT_CHECK_IN), BERLIN
    )


def departure_at(rsv: Row) -> datetime:
    actual = rsv["actual_checkout_at"] if "actual_checkout_at" in rsv else None
    if actual is not None:
        return actual.astimezone(BERLIN)
    approved = rsv["approved_checkout_at"] if "approved_checkout_at" in rsv else None
    if approved is not None:
        return approved.astimezone(BERLIN)
    return datetime.combine(
        rsv["departure_date"], _clock(rsv["check_out_time"], DEFAULT_CHECK_OUT), BERLIN
    )


def short_dates(a: date, b: date) -> str:
    """``3–6 Dec`` style, for summaries."""
    if a.month == b.month:
        return f"{a.day}–{b.day} {b.strftime('%b')}"
    return f"{a.day} {a.strftime('%b')}–{b.day} {b.strftime('%b')}"


def nights_between(lo: date, hi: date) -> list[date]:
    """Nights from ``lo`` up to, not including, ``hi``."""
    return [lo + timedelta(days=i) for i in range((hi - lo).days)]


async def unit_rows(tx: Tx) -> dict[str, Row]:
    return {u["resource_id"]: u for u in await tx.all(tx.select(units))}


async def reservation(tx: Tx, reservation_id: str | None) -> Row | None:
    return await tx.get(reservations, reservation_id) if reservation_id else None


async def add_finding(
    tx: Tx,
    services: Any,
    task: Any,
    *,
    check: str,
    dedupe_key: str,
    summary: str,
    situation_type: str | None = None,
    subject_ref: str | None = None,
    proof: Iterable[str] = (),
    affected_stays: Iterable[str] = (),
    deadline_at: datetime | None = None,
    city: str | None = None,
    property_id: str | None = None,
    severity: int = 50,
    case_id: int | None = None,
    fault_id: int | None = None,
) -> Row | None:
    """Insert a finding. Returns ``None`` when one with this dedupe key already exists."""
    stmt = (
        insert(findings)
        .values(
            organisation_id=tx.org,
            check=check,
            task_id=task["id"] if task is not None else None,
            summary=summary,
            situation_type=situation_type,
            subject_ref=subject_ref,
            proof=list(proof),
            affected_stays=list(affected_stays),
            deadline_at=deadline_at,
            city=city,
            property_id=property_id,
            severity=severity,
            case_id=case_id,
            fault_id=fault_id,
            status="open",
            dedupe_key=dedupe_key,
            at=services.now(),
        )
        .on_conflict_do_nothing(constraint="uq_findings_dedupe")
        .returning(findings)
    )
    return await tx.first(stmt)


async def emit_finding(
    tx: Tx, services: Any, finding: Row, refs: dict[str, Any], text: str | None = None
) -> bool:
    """One ``finding`` event for this finding. Returns True when a new event was stored."""
    body = {"check": finding["check"], "finding_id": finding["id"], **refs}
    event_id, duplicate = await enqueue(
        tx,
        services,
        internal(
            "finding",
            services.now(),
            body,
            text or finding["summary"],
            dedupe=f"finding:{finding['dedupe_key']}",
        ),
    )
    await tx.set(findings, finding["id"], event_id=event_id)
    return not duplicate


def result(events: int = 0, found: int = 0, **extra: Any) -> dict[str, Any]:
    return {"events": events, "findings": found, **extra}
