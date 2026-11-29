"""Faults, their impacts and fault updates (plan sections 5 and 17).

A fault keeps its owner team until the repair is proven, whoever checks out in the
meantime. When its status or estimate changes, a ``fault_update`` event goes to the
case of every stay in ``impacts``. Only the fault's owner team (or a ticket owner)
changes a shared estimate; a guest's report is a ``claimed`` fact.
"""

from datetime import date, datetime, timedelta
from typing import Any

import sqlalchemy as sa

from app.db.models import faults, impacts, reservations, units
from app.db.session import Row, Tx
from app.events.envelope import internal
from app.events.queue import enqueue
from app.events.stream import Audience
from app.timeutil import DEFAULT_ZONE as BERLIN

LIVE = ("booked", "confirmed", "pre_checkin", "during_stay")


async def find_open(
    tx: Tx, *, scope_id: str | None = None, family: str | None = None, goal_key: str | None = None
) -> Row | None:
    where = [faults.c.status == "open"]
    if goal_key:
        where.append(faults.c.goal_key == goal_key)
    else:
        if scope_id:
            where.append(faults.c.scope_id == scope_id)
        if family:
            where.append(faults.c.family == family)
    return await tx.first(tx.select(faults, *where).order_by(faults.c.id))


async def open_fault(
    tx: Tx,
    services: Any,
    *,
    kind: str,
    scope: str,
    scope_id: str,
    symptom: str,
    title: str | None = None,
    family: str | None = None,
    owner_party: str | None = None,
    owner_team: str | None = None,
    eta_at: datetime | None = None,
    eta_status: str = "unknown",
    effective_from: datetime | None = None,
    effective_to: datetime | None = None,
    source_ref: str | None = None,
    goal_key: str | None = None,
) -> tuple[Row, bool]:
    existing = (
        await find_open(tx, goal_key=goal_key)
        if goal_key
        else await find_open(tx, scope_id=scope_id, family=family)
    )
    if existing:
        return existing, False
    now = services.now()
    # Pin a playbook and ruleset_seq on the fault so it runs through the same loop as a need (section 8).
    from app.playbooks import store as pb_store
    from app.rules import store as rule_store

    pb_key = {
        "lock_battery": "lock_battery_low",
        "double_booking": "double_booking_move",
    }.get(family or "") or (
        "planned_change" if kind in ("planned_work", "access_change") else "building_outage"
    )
    got = await pb_store.active(tx, pb_key)
    pb_id = got[1].id if got else None
    pb_ver_id = got[0]["id"] if got else None
    first_step = got[1].steps[0].step_id(0) if got and got[1].steps else None
    seq = await rule_store.current_seq(tx)
    row = await tx.insert(
        faults,
        {
            "kind": kind,
            "scope": scope,
            "scope_id": scope_id,
            "title": title or symptom,
            "symptom": symptom,
            "family": family,
            "owner_party": owner_party,
            "owner_team": owner_team,
            "eta_at": eta_at,
            "eta_status": eta_status,
            "effective_from": effective_from,
            "effective_to": effective_to,
            "source_ref": source_ref,
            "goal_key": goal_key,
            "playbook_id": pb_id,
            "playbook_version_id": pb_ver_id,
            "ruleset_seq": seq,
            "step": first_step,
            "lane": "constrained",
            "created_at": now,
            "updated_at": now,
        },
    )
    from app.agent.session import ensure
    from app.ranking.score import rank_fault

    await ensure(tx, "fault", row["id"])
    await rank_fault(tx, services, row["id"])
    if family:
        from app.ontology import ground as ontology_ground

        await ontology_ground.run_cascades(
            tx,
            services,
            from_key=f"fault:{family}",
            unit_id=scope_id if scope == "unit" else None,
            fault_id=int(row["id"]),
        )
    services.bus.publish(
        "case.updated", row["id"], f"fault opened: {symptom}", now, Audience(), fault=True
    )
    return row, True


async def unit_ids_in_scope(tx: Tx, fault: Row) -> list[str]:
    col = {
        "unit": units.c.resource_id,
        "building": units.c.building_id,
        "property": units.c.property_id,
    }[fault["scope"]]
    return list(
        await tx.scalars(tx.select_cols(units, units.c.resource_id).where(col == fault["scope_id"]))
    )


def _window(fault: Row) -> tuple[date | None, date | None]:
    lo = fault["effective_from"].astimezone(BERLIN).date() if fault["effective_from"] else None
    hi_dt = fault["effective_to"] or (fault["eta_at"] if fault["kind"] != "access_change" else None)
    hi = hi_dt.astimezone(BERLIN).date() if hi_dt else None
    return lo, hi


async def overlapping_stays(tx: Tx, fault: Row, now: datetime) -> list[Row]:
    """Live stays in the fault's scope that overlap it and have not ended."""
    unit_ids = await unit_ids_in_scope(tx, fault)
    if not unit_ids:
        return []
    lo, hi = _window(fault)
    today = now.astimezone(BERLIN).date()
    where = [
        reservations.c.unit_id.in_(unit_ids),
        reservations.c.lifecycle_state.in_(LIVE),
        reservations.c.departure_date >= today,
    ]
    if fault["kind"] == "access_change" and lo:
        # A stay is affected if it is in the flat when the change happens.
        where += [reservations.c.arrival_date <= lo, reservations.c.departure_date >= lo]
    else:
        if lo:
            where.append(reservations.c.departure_date >= lo)
        if hi:
            where.append(reservations.c.arrival_date <= hi)
        else:
            where.append(reservations.c.arrival_date <= today + timedelta(days=3))
    return await tx.all(tx.select(reservations, *where).order_by(reservations.c.arrival_date))


async def add_impact(
    tx: Tx, fault_id: int, reservation_id: str, case_id: int | None, state: str = "possible"
) -> bool:
    stmt = (
        sa.dialects.postgresql.insert(impacts)
        .values(
            organisation_id=tx.org,
            fault_id=fault_id,
            reservation_id=reservation_id,
            case_id=case_id,
            state=state,
        )
        .on_conflict_do_nothing(constraint="uq_impacts_fault_reservation")
        .returning(impacts.c.id)
    )
    return (await tx.scalar(stmt)) is not None


async def impacted(tx: Tx, fault_id: int) -> list[Row]:
    return await tx.all(tx.select(impacts, impacts.c.fault_id == fault_id).order_by(impacts.c.id))


async def emit_update(
    tx: Tx, services: Any, fault: Row, what: str, *, case_ids: list[int] | None = None
) -> int:
    """A ``fault_update`` to the case of every impacted stay (or the given ones)."""
    rows = await impacted(tx, fault["id"])
    targets = (
        case_ids
        if case_ids is not None
        else [r["case_id"] for r in rows if r["case_id"] and r["state"] != "ruled_out"]
    )
    now = services.now()
    for cid in targets:
        await enqueue(
            tx,
            services,
            internal(
                "fault_update",
                now,
                {"fault_id": fault["id"], "case_id": cid, "what": what},
                f"Fault {fault['id']} ({fault['symptom']}): {what}",
                dedupe=f"fault:{fault['id']}:{cid}:{what}:{now.isoformat()}",
            ),
        )
    prop_ids: tuple[str, ...] = ()
    if fault["scope"] == "property":
        prop_ids = (fault["scope_id"],)
    elif fault["scope"] == "unit":
        u = await tx.get(units, fault["scope_id"])
        prop_ids = (u["property_id"],) if u and u["property_id"] else (fault["scope_id"],)
    elif fault["scope"] == "building":
        u = await tx.first(tx.select(units, units.c.building_id == fault["scope_id"]))
        prop_ids = (u["property_id"],) if u and u["property_id"] else (fault["scope_id"],)
    services.bus.publish(
        "issue.updated",
        fault["id"],
        f"{fault['symptom']}: {what}",
        now,
        Audience(property_ids=prop_ids),
    )
    return len(targets)


async def set_eta(
    tx: Tx, services: Any, fault_id: int, *, eta_at: datetime | None, eta_status: str, by: str
) -> Row:
    row = await tx.set(
        faults, fault_id, eta_at=eta_at, eta_status=eta_status, updated_at=services.now()
    )
    assert row is not None
    from app.ranking.score import rank_linked

    await rank_linked(tx, services, fault_id=fault_id)
    await emit_update(tx, services, row, f"estimate {eta_status} by {by}")
    return row


async def record_claim(
    tx: Tx, services: Any, fault_id: int, *, claimed_eta: datetime | None, source_ref: str
) -> Row:
    """A guest's report of a new estimate: stored as claimed, the estimate stays."""
    from app.facts.store import add_source

    await add_source(
        tx,
        subject=f"fault:{fault_id}",
        attribute="eta",
        value=claimed_eta.isoformat() if claimed_eta else "unknown",
        source_type="guest",
        source_ref=source_ref,
        source_at=services.now(),
    )
    row = await tx.set(faults, fault_id, claimed_eta_at=claimed_eta, updated_at=services.now())
    assert row is not None
    return row


async def close(tx: Tx, services: Any, fault_id: int, *, by: str, proof: str) -> Row:
    row = await tx.set(
        faults, fault_id, status="closed", closed_at=services.now(), updated_at=services.now()
    )
    assert row is not None
    from app.scheduler.handlers import end_tasks_for

    await end_tasks_for(tx, fault_id=fault_id, reason="fault closed")
    await tx.execute(
        tx.update(impacts, impacts.c.fault_id == fault_id, impacts.c.state != "ruled_out").values(
            state="recovered"
        )
    )
    await emit_update(tx, services, row, f"resolved ({proof}) by {by}")
    return row
