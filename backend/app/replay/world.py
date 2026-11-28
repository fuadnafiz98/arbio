"""Keeps the pack's timeline consistent with what the engine did (plan section 28).

- The 18:30 "battery critical" and 23:46 "lock not reachable" events are withheld once a
  battery job on that lock is proven, and Daniel's 23:46 code entry then produces a
  "door opened" event (his lockout messages, which follow from the failure, too).
- The 4 December "someone is living here" message is withheld once a stay moved (a
  conditional predicate covers it).
- A correct key box code sent to Daniel releases his 00:40 message from inside.
- An added "repair confirmed" event closes the S04 fault, because the pack never ends it.
- The world plays the vendors: an offer is accepted after a short while (unless the
  branch says it is declined), the work is reported done at its planned time with the
  proof its type needs, and a lock reports its new battery level.
"""

import re
from datetime import timedelta
from typing import Any

from app.db.models import (
    OPEN_TICKET_STATUSES,
    events,
    faults,
    locks,
    sim_state,
    tickets,
    vendors,
)
from app.db.session import Tx
from app.events.envelope import EventIn
from app.events.queue import enqueue
from app.ingest import credentials as vault_store
from app.replay.situations import ScheduledEvent
from app.tickets import service as ticket_service

DANIEL = "rsv-198d6c3f0eda"
STUDIO11_LOCK = "sml-a8eb8ee4c426"
# What a person reading the key box on site would find: the newer note is right.
TRUE_VALUES = {"{{cred:unt-04d1cfc2733a:backup_key}}": "2580"}
ACCEPT_AFTER = timedelta(minutes=10)
WORK_TAKES = timedelta(minutes=30)


async def branch(tx: Tx) -> dict[str, Any]:
    row = await tx.get(sim_state, tx.org)
    return dict(row["branch"] or {}) if row else {}


async def battery_proven(tx: Tx, lock_id: str = STUDIO11_LOCK) -> bool:
    lock = await tx.get(locks, lock_id)
    if not lock:
        return False
    return (
        await tx.count(
            tickets,
            tickets.c.unit_id == lock["unit_id"],
            tickets.c.proof_type == "device_reading",
            tickets.c.status == "proven",
            tickets.c.source == "engine",
        )
        > 0
    )


async def daniel_got_in(tx: Tx, services: Any) -> bool:
    opened = await tx.all(
        tx.select(
            events,
            events.c.kind == "device_event",
            events.c.refs["reservationResourceId"].astext == DANIEL,
        )
    )
    if any(
        re.search(
            r"apartment door opened|door opened with daniel's personal code", e["text"] or "", re.I
        )
        and (e["refs"] or {}).get("smartLockResourceId") == STUDIO11_LOCK
        for e in opened
    ):
        return True
    from app.replay.conditions import _messages_to

    handle = "{{cred:unt-04d1cfc2733a:backup_key}}"
    sent = any(handle in m["text"] for m in await _messages_to(tx, DANIEL))
    if not sent:
        return False
    value = await vault_store.reveal(tx, services.vault, handle, services.now())
    return value == TRUE_VALUES[handle]


async def withhold(tx: Tx, services: Any, ev: ScheduledEvent) -> str | None:
    """A reason when this pack event cannot happen any more, or None."""
    key = ev.dedupe_key
    if key in ("S02:1", "S02:5", "S02:6", "S02:7", "S02:8") and await battery_proven(tx):
        return "the battery job is proven; the lock works"
    return None


def replacement(ev: ScheduledEvent) -> EventIn | None:
    """With a working lock, Daniel's code entry opens the door."""
    if ev.dedupe_key == "S02:5":
        return EventIn(
            at=ev.at,
            kind="device_event",
            source="replay",
            by="System",
            refs={"reservationResourceId": DANIEL, "smartLockResourceId": STUDIO11_LOCK},
            text="Keypad Lindenhof 11: Apartment door opened with Daniel's personal code.",
            dedupe_key="world:S02:door_opened",
        )
    return None


async def react(tx: Tx, services: Any) -> int:
    """The world's moves after a step: vendors answer and work, devices report."""
    now = services.now()
    b = await branch(tx)
    moves = 0
    vrows = {v["id"]: v for v in await tx.all(tx.select(vendors))}
    for t in await tx.all(
        tx.select(
            tickets,
            tickets.c.source == "engine",
            tickets.c.owner_type == "vendor",
            tickets.c.status.in_(OPEN_TICKET_STATUSES),
        ).order_by(tickets.c.id)
    ):
        vendor = vrows.get(int(t["owner_ref"])) if str(t["owner_ref"]).isdigit() else None
        if vendor is None:
            continue
        name = vendor["name"]
        if t["status"] == "offered" and now - t["updated_at"] >= ACCEPT_AFTER:
            if (
                b.get("S02") == "job_declined"
                and name == "Arbio Field Ops Berlin"
                and t["unit_id"] == "unt-04d1cfc2733a"
            ):
                await _decline(
                    tx, services, t, name, "Sophie is at another emergency until late tonight"
                )
            else:
                planned = t["planned_at"] or now + timedelta(minutes=30)
                t = await ticket_service.transition(
                    tx,
                    services,
                    t,
                    "accepted",
                    by=name,
                    accepted_by=name,
                    accepted_at=now,
                    planned_at=planned,
                )
                await ticket_service.add_update(
                    tx, t["id"], by=name, kind="note", body={"note": "accepted (simulated)"}, at=now
                )
                await ticket_service.notify_sessions(tx, services, t, "accepted", by=name)
            moves += 1
        elif t["status"] == "accepted" and t["planned_at"] and now >= t["planned_at"] + WORK_TAKES:
            await _do_work(tx, services, t, name)
            moves += 1
    moves += await _repair_confirmed(tx, services)
    return moves


async def _decline(tx: Tx, services: Any, t: Any, name: str, reason: str) -> None:
    city_team = "property_management_de"
    excluded = sorted(set(t["excluded_vendor_ids"] or []) | {int(t["owner_ref"])})
    t = await ticket_service.transition(
        tx,
        services,
        t,
        "open",
        by=name,
        owner_type="team",
        owner_ref=city_team,
        excluded_vendor_ids=excluded,
    )
    await ticket_service.add_update(
        tx, t["id"], by=name, kind="note", body={"declined": reason}, at=services.now()
    )
    await ticket_service.notify_sessions(
        tx, services, t, "declined", by=name, extra={"reason": reason}
    )


async def _do_work(tx: Tx, services: Any, t: Any, name: str) -> None:
    now = services.now()
    proof_type = t["proof_type"]
    t = await ticket_service.transition(
        tx, services, t, "done_claimed", by=name, result={"note": "done (simulated)"}
    )
    proof: dict[str, Any] | None = None
    if proof_type == "photo":
        proof = {"kind": "photo", "url": f"/uploads/sim-{t['id']}.jpg"}
    elif proof_type == "staff_note":
        proof = {"kind": "staff_note", "note": "Done on site.", "by_role": "vendor"}
    elif proof_type == "reading" and (t["brief"] or {}).get("handle"):
        handle = t["brief"]["handle"]
        truth = TRUE_VALUES.get(handle)
        result = (
            await vault_store.confirm_by_reading(tx, services.vault, handle, truth, by=name)
            if truth
            else "no_match"
        )
        proof = {"kind": "reading", "match": result == "confirmed"}
    elif proof_type == "device_reading":
        lock = await tx.first(
            tx.select(locks, locks.c.unit_id == t["unit_id"], locks.c.provider == "vendor_b")
        )
        if lock:
            await enqueue(
                tx,
                services,
                EventIn(
                    at=now,
                    kind="device_event",
                    source="replay",
                    by="System",
                    refs={"smartLockResourceId": lock["resource_id"]},
                    text=f"Smart lock {lock['name']}: battery 100 %, online.",
                    dedupe_key=f"world:battery:{t['id']}",
                ),
            )
    if proof:
        t = await tx.set(tickets, t["id"], proof=list(t["proof"] or []) + [proof])
        from app.tickets.proof import satisfies

        if satisfies(proof_type, proof):
            t = await ticket_service.transition(tx, services, t, "proven", by="engine")
    await ticket_service.notify_sessions(tx, services, t, t["status"], by=name)


async def _repair_confirmed(tx: Tx, services: Any) -> int:
    """The pack never ends the front building outage; the world confirms the repair."""
    now = services.now()
    n = 0
    for f in await tx.all(
        tx.select(
            faults,
            faults.c.status == "open",
            faults.c.owner_party == "building_management",
            faults.c.kind == "planned_work",
        )
    ):
        if not f["eta_at"] or f["eta_status"] != "confirmed" or now < f["eta_at"]:
            continue
        # In S04 the work overran: a new notice says Monday. The repair is confirmed only
        # once the owner team has confirmed a later estimate and that time has passed.
        if f["eta_at"].date() <= f["created_at"].date():
            continue
        _, dup = await enqueue(
            tx,
            services,
            EventIn(
                at=now,
                kind="email",
                source="replay",
                by="Hausverwaltung Brandl",
                refs={},
                text="Hausverwaltung Brandl: Die Arbeiten an der Zentralheizung im Vorderhaus Lindenhofer Str. 38 sind abgeschlossen, Heizung und Warmwasser funktionieren wieder. Repair confirmed.",
                dedupe_key=f"world:repair:{f['id']}",
            ),
        )
        n += 0 if dup else 1
    return n


__all__ = ["battery_proven", "daniel_got_in", "react", "replacement", "withhold"]
