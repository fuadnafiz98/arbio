"""Device events: the lock's own reports (plan section 21; replay world in section 28).

A battery or reachability report updates the lock and joins the unit's lock fault. A
door opened with a guest's code is proof ``lock_opened`` for that guest's access need.
A battery reading after a change is the device reading that proves the battery job.
"""

import re
from typing import Any

from app.cases import service as case_service
from app.db.models import OPEN_TICKET_STATUSES, faults, locks, needs, tickets, units
from app.db.session import Row, Tx
from app.faults import service as fault_service


async def record_proof(tx: Tx, need: Row, term: str) -> Row:
    seen = list(need["proof_seen"] or [])
    if term not in seen:
        seen.append(term)
    row = await tx.set(needs, need["id"], proof_seen=seen)
    assert row is not None
    return row


async def route_device(tx: Tx, services: Any, ev: Row, routed: Any) -> None:
    from app.routing.pipeline import _case_target, _fault_target

    refs = ev["refs"] or {}
    text = (ev["text"] or "").lower()
    now = services.now()
    lock = (
        await tx.get(locks, refs.get("smartLockResourceId"))
        if refs.get("smartLockResourceId")
        else None
    )
    rid = refs.get("reservationResourceId")

    if lock and (m := re.search(r"battery[^\d]{0,20}(\d{1,3})\s*%", text)):
        level = int(m.group(1))
        await tx.set(locks, lock["resource_id"], battery=level, last_seen_at=now)
        if level >= 80:
            # A device reading after a battery change proves the job.
            from app.tickets.service import add_update, notify_sessions, transition

            for t in await tx.all(
                tx.select(
                    tickets,
                    tickets.c.unit_id == lock["unit_id"],
                    tickets.c.proof_type == "device_reading",
                    tickets.c.status.in_(OPEN_TICKET_STATUSES),
                )
            ):
                proof = list(t["proof"] or []) + [
                    {
                        "kind": "device_reading",
                        "ok": True,
                        "battery": level,
                        "lock_id": lock["resource_id"],
                    }
                ]
                await tx.set(tickets, t["id"], proof=proof)
                t = await tx.get(tickets, t["id"])
                if t["status"] in ("done_claimed", "accepted", "offered", "open", "blocked"):
                    if t["status"] != "done_claimed":
                        t = await transition(tx, services, t, "done_claimed", by="device")
                    t = await transition(tx, services, t, "proven", by="device")
                await add_update(
                    tx, t["id"], by="device", kind="note", body={"battery": level}, at=now
                )
                await notify_sessions(tx, services, t, "proven", by="device")
            return
    if lock and re.search(r"not reachable|offline|nicht erreichbar", text):
        await tx.set(locks, lock["resource_id"], status="offline", last_seen_at=now)
    if lock and re.search(r"opened", text):
        await tx.set(locks, lock["resource_id"], lock_state="unlocked", last_seen_at=now)

    # The guest's own access: proof for their access need.
    if rid:
        case = await case_service.open_case_for(tx, rid)
        if (
            case
            and case["unit_id"]
            and lock
            and lock["scope_type"] == "unit"
            and lock["unit_id"] == case["unit_id"]
            and re.search(r"\bopened\b", text)
        ):
            for need in await tx.all(
                tx.select(
                    needs,
                    needs.c.case_id == case["id"],
                    needs.c.status == "open",
                    needs.c.situation_type == "cannot_get_in",
                )
            ):
                await record_proof(tx, need, "lock_opened")
        if case:
            await _case_target(tx, routed, case)

    # Battery and reachability problems belong to the unit's lock fault.
    if lock and lock["unit_id"] and re.search(r"battery|not reachable|offline", text):
        unit = await tx.get(units, lock["unit_id"])
        fault, _ = await fault_service.open_fault(
            tx,
            services,
            kind="fault",
            scope="unit",
            scope_id=lock["unit_id"],
            symptom=f"Smart lock {unit['name'] if unit else ''}: {ev['text']}",
            title="Smart lock battery low",
            family="lock_battery",
            owner_party="arbio",
            owner_team="property_management_de"
            if (unit and unit["city"] == "Berlin")
            else "property_management_at",
            source_ref=f"event:{ev['id']}",
            goal_key=f"lock_battery:{lock['resource_id']}",
        )
        await _fault_target(tx, routed, fault["id"], note=ev["text"])
        return
    if not routed.targets:
        open_access = await tx.first(
            tx.select(faults, faults.c.status == "open", faults.c.kind == "access_change")
        )
        if open_access and re.search(r"code changes", text):
            await _fault_target(tx, routed, open_access["id"])
