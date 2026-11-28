"""``lock_health``: a lock under 20 % battery or offline, with a stay inside 72 hours.

Also names the conflicting credentials of the same flat (section 12: the startup sweep
gets the key box code checked in daylight, on the same visit as the battery job), and
writes a ``devices`` report for the property manager.
"""

from datetime import timedelta
from typing import Any

from app.db.models import facts, locks, reports, reservations
from app.events.stream import Audience
from app.scheduler.handlers.base import (
    LIVE,
    add_finding,
    arrival_at,
    departure_at,
    emit_finding,
    iso,
    local_date,
    result,
    unit_rows,
)

LOW_BATTERY = 20
HORIZON = timedelta(hours=72)


def lock_flag(lock: Any) -> str:
    if (lock["status"] or "").lower() == "offline":
        return "offline"
    if lock["battery"] is not None and lock["battery"] < LOW_BATTERY:
        return "low_battery"
    return "ok"


def units_in_scope(lock: Any, units: dict[str, Any]) -> list[str]:
    if lock["unit_id"]:
        return [lock["unit_id"]]
    col = {"building": "building_id", "property": "property_id"}.get(lock["scope_type"] or "")
    if not col:
        return []
    return [uid for uid, u in units.items() if u[col] == lock["scope_id"]]


async def run(services: Any, task: Any) -> dict[str, Any]:
    now = services.now()
    events = found = 0
    published: list[tuple[str, str, str, str]] = []
    async with services.db.tx() as tx:
        units = await unit_rows(tx)
        flagged = [
            lk
            for lk in await tx.all(tx.select(locks).order_by(locks.c.resource_id))
            if lock_flag(lk) != "ok"
        ]
        if not flagged:
            return result()
        stays = await tx.all(
            tx.select(
                reservations,
                reservations.c.lifecycle_state.in_(LIVE),
                reservations.c.departure_date >= local_date(now),
                reservations.c.arrival_date <= local_date(now + HORIZON),
            ).order_by(reservations.c.arrival_date, reservations.c.resource_id)
        )
        for lock in flagged:
            scope = set(units_in_scope(lock, units))
            near = [
                r
                for r in stays
                if r["unit_id"] in scope
                and departure_at(r) > now
                and arrival_at(r) <= now + HORIZON
            ]
            if not near:
                continue
            stay = near[0]  # the guest in the flat, or the next one to arrive
            unit = units[stay["unit_id"]]
            flag = lock_flag(lock)
            arrives = arrival_at(stay)
            conflicts = await _conflicting_credentials(tx, unit)
            what = f"battery at {lock['battery']} %" if flag == "low_battery" else "lock offline"
            in_flat = arrives <= now
            summary = f"{lock['name']}: {what}, " + (
                f"{stay['guest_name']} is in {unit['name']}"
                if in_flat
                else f"{stay['guest_name']} arrives in {unit['name']} on "
                f"{arrives.strftime('%a %d %b')} (check-in from {arrives.strftime('%H:%M')})"
            )
            if conflicts:
                summary += "; conflicting " + ", ".join(c["attribute"] for c in conflicts)
            finding = await add_finding(
                tx,
                services,
                task,
                check="lock_health",
                dedupe_key=f"lock_health:{lock['resource_id']}:{stay['resource_id']}:{flag}",
                summary=summary,
                situation_type="lock_battery_low",
                subject_ref=lock["resource_id"],
                proof=[lock["resource_id"], stay["resource_id"]]
                + [f"fact:{c['fact_id']}" for c in conflicts],
                affected_stays=[stay["resource_id"]],
                deadline_at=max(arrives, now),
                city=unit["city"],
                property_id=unit["property_id"],
                severity=85 if arrives - now < timedelta(hours=24) else 70,
            )
            item = {
                "lock_id": lock["resource_id"],
                "name": lock["name"],
                "unit_id": unit["resource_id"],
                "unit_name": unit["name"],
                "status": lock["status"],
                "battery": lock["battery"],
                "last_seen_at": iso(lock["last_seen_at"]),
                "flag": flag,
                "next_arrival_at": iso(arrives),
            }
            created_report = await _write_report(tx, now, unit["property_id"], item)
            if created_report:
                published.append(
                    ("report.created", unit["property_id"], "devices report", lock["resource_id"])
                )
            if finding is None:
                continue
            found += 1
            refs: dict[str, Any] = {
                "unit_id": unit["resource_id"],
                "lock_id": lock["resource_id"],
                "battery": lock["battery"],
                "status": lock["status"],
                "next_reservation_id": stay["resource_id"],
                "arrival_at": iso(arrives),
                "situation_type": "lock_battery_low",
            }
            if conflicts:
                refs["conflicting_credentials"] = conflicts
            events += await emit_finding(tx, services, finding, refs)
            published.append(
                (
                    "device.flagged",
                    unit["property_id"],
                    f"{lock['name']}: {what}",
                    lock["resource_id"],
                )
            )
    for kind, property_id, summary, lock_id in published:
        services.bus.publish(kind, lock_id, summary, now, Audience(property_ids=(property_id,)))
    return result(events, found)


async def _conflicting_credentials(tx: Any, unit: Any) -> list[dict[str, Any]]:
    subjects = [s for s in (unit["resource_id"], unit["building_id"], unit["property_id"]) if s]
    rows = await tx.all(
        tx.select(
            facts,
            facts.c.subject.in_(subjects),
            facts.c.is_credential.is_(True),
            facts.c.status == "conflicting",
        ).order_by(facts.c.id)
    )
    return [
        {
            "fact_id": f["id"],
            "attribute": f["attribute"],
            # Credential facts hold the handle, never the value.
            "handle": f["value"] if (f["value"] or "").startswith("{{cred:") else None,
        }
        for f in rows
    ]


async def _write_report(tx: Any, now: Any, property_id: str | None, item: dict[str, Any]) -> bool:
    """One ``devices`` report per property and local day; returns True when created."""
    period = local_date(now).isoformat()
    existing = await tx.first(
        tx.select(
            reports,
            reports.c.kind == "devices",
            reports.c.period == period,
            reports.c.property_id == property_id,
        )
    )
    items = [i for i in (existing["items"] if existing else []) if i["lock_id"] != item["lock_id"]]
    items.append(item)
    items.sort(key=lambda i: i["name"] or "")
    summary = f"{len(items)} lock{'s' if len(items) != 1 else ''} need attention: " + "; ".join(
        f"{i['name']} "
        + (f"battery {i['battery']} %" if i["flag"] == "low_battery" else str(i["flag"]))
        for i in items
    )
    if existing:
        await tx.set(reports, existing["id"], items=items, summary=summary, at=now)
        return False
    await tx.insert(
        reports,
        {
            "kind": "devices",
            "period": period,
            "property_id": property_id,
            "summary": summary,
            "items": items,
            "at": now,
        },
    )
    return True
