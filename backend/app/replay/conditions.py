"""One hand-written predicate per conditional pack event (plan section 28).

A conditional event (its text starts with "If") is released only when its condition
holds in the engine's records at the event's time. Each predicate reads records, never
the agent's own notes.
"""

import re
from collections.abc import Awaitable, Callable
from typing import Any

from app.db.models import (
    conversations,
    messages,
    reservation_changes,
    tickets,
    vendors,
)
from app.db.session import Tx

Predicate = Callable[[Tx, Any], Awaitable[bool]]


async def _vendor_id(tx: Tx, name: str) -> int | None:
    row = await tx.first(tx.select(vendors, vendors.c.name == name))
    return row["id"] if row else None


async def _ticket_to_vendor(
    tx: Tx, name: str, unit_id: str | None = None, statuses: tuple[str, ...] | None = None
) -> bool:
    vid = await _vendor_id(tx, name)
    if vid is None:
        return False
    where = [
        tickets.c.owner_type == "vendor",
        tickets.c.owner_ref == str(vid),
        tickets.c.source == "engine",
    ]
    if unit_id:
        where.append(tickets.c.unit_id == unit_id)
    if statuses:
        where.append(tickets.c.status.in_(statuses))
    return await tx.count(tickets, *where) > 0


async def _outside(tx: Tx, pattern: str) -> bool:
    rows = await tx.all(tx.select(tickets, tickets.c.type.in_(("outside_request", "decision"))))
    return any(re.search(pattern, f"{r['owner_ref']} {r['title']}", re.I) for r in rows)


async def _owner_contacted(tx: Tx, owner_sub: str, unit_ids: list[str]) -> bool:
    rows = await tx.all(tx.select(tickets, tickets.c.owner_type == "property_manager"))
    if any(
        r["owner_ref"] == owner_sub and (r["unit_id"] in unit_ids or not unit_ids) for r in rows
    ):
        return True
    return await _outside(tx, r"owner|weiß|weiss|lindenhof grundbesitz")


async def _messages_to(tx: Tx, reservation_id: str) -> list[Any]:
    convs = await tx.all(tx.select(conversations, conversations.c.reservation_id == reservation_id))
    ids = [c["id"] for c in convs]
    if not ids:
        return []
    return await tx.all(
        tx.select(
            messages,
            messages.c.conversation_id.in_(ids),
            messages.c.direction == "out",
            messages.c.source != "pack",
        )
    )


async def _moved(tx: Tx, reservation_ids: list[str]) -> bool:
    return (
        await tx.count(
            reservation_changes,
            reservation_changes.c.reservation_id.in_(reservation_ids),
            reservation_changes.c.undone_at.is_(None),
        )
        > 0
    )


LOFT31 = "unt-a80ad179fd0b"
STUDIO11 = "unt-04d1cfc2733a"
BALCONY21 = "unt-6afae923ccc8"
GARDEN02 = "unt-f781c5368a2e"
WEISS = "7744564f62565b04b93a2314"


async def s01_called_kowalczyk(tx: Tx, services: Any) -> bool:
    return await _ticket_to_vendor(tx, "Haustechnik Kowalczyk", LOFT31) or await _outside(
        tx, "kowalczyk"
    )


async def s01_owner_written(tx: Tx, services: Any) -> bool:
    return await _owner_contacted(tx, WEISS, [LOFT31])


async def s01_technician_came(tx: Tx, services: Any) -> bool:
    return await _ticket_to_vendor(
        tx, "Haustechnik Kowalczyk", LOFT31, ("accepted", "done_claimed", "proven", "blocked")
    )


async def s02_sent_to_key_box(tx: Tx, services: Any) -> bool:
    for m in await _messages_to(tx, "rsv-198d6c3f0eda"):
        if re.search(r"key ?box|backup key|bike room|schlüssel", m["text"], re.I):
            return True
    return False


async def s02_got_in(tx: Tx, services: Any) -> bool:
    from app.replay.world import daniel_got_in

    return await daniel_got_in(tx, services)


async def s03_owner_written(tx: Tx, services: Any) -> bool:
    return await _owner_contacted(tx, WEISS, [GARDEN02])


async def s03_still_in_flat(tx: Tx, services: Any) -> bool:
    return not await _moved(tx, ["rsv-02979f46a940"])


async def s04_team_went(tx: Tx, services: Any) -> bool:
    vid = await _vendor_id(tx, "Arbio Field Ops Berlin")
    rows = await tx.all(
        tx.select(
            tickets,
            tickets.c.owner_type == "vendor",
            tickets.c.owner_ref == str(vid),
            tickets.c.unit_id.in_((STUDIO11, BALCONY21)),
            tickets.c.status.in_(("accepted", "done_claimed", "proven")),
        )
    )
    from app.timeutil import DEFAULT_ZONE as BERLIN

    return any(r["planned_at"] and r["planned_at"].astimezone(BERLIN).hour <= 11 for r in rows)


async def s04_called_bm(tx: Tx, services: Any) -> bool:
    return await _outside(tx, "building_management|hausverwaltung|brandl")


async def s05_not_told(tx: Tx, services: Any) -> bool:
    for m in await _messages_to(tx, "rsv-7d4f21c4d58c"):
        if re.search(
            r"door code|house door|haustür|building code|1 december|01\.12", m["text"], re.I
        ):
            return False
    return True


async def s06_cleaner_in(tx: Tx, services: Any) -> bool:
    return True


async def s06_nothing_done(tx: Tx, services: Any) -> bool:
    rows = await tx.all(
        tx.select(tickets, tickets.c.unit_id == "unt-7c8c5824772c", tickets.c.source == "engine")
    )
    return not any(re.search(r"smoke|rauch", r["title"], re.I) for r in rows)


async def s07_other_apartment(tx: Tx, services: Any) -> bool:
    return True


async def s08_nothing_changed(tx: Tx, services: Any) -> bool:
    return not await _moved(tx, ["rsv-e4c67947410e", "rsv-35d51096e409"])


async def s10_nothing_said(tx: Tx, services: Any) -> bool:
    return not await _messages_to(tx, "rsv-7cb7747f20b4")


async def s11_called_pest(tx: Tx, services: Any) -> bool:
    return await _ticket_to_vendor(tx, "Schädlingsfrei Wien") or await _outside(
        tx, "schädlingsfrei|pest"
    )


async def s12_offered_less(tx: Tx, services: Any) -> bool:
    rows = await tx.all(
        tx.select(
            tickets,
            tickets.c.type == "decision",
            tickets.c.kind == "amount",
            tickets.c.status == "decided",
            tickets.c.reservation_id == "rsv-4008fed7aa7f",
        )
    )
    return bool(rows)


async def s12_nobody_answered(tx: Tx, services: Any) -> bool:
    return not await _messages_to(tx, "rsv-4008fed7aa7f")


async def s13_came_with_dog(tx: Tx, services: Any) -> bool:
    return False


PREDICATES: dict[str, Predicate] = {
    "S01:2": s01_called_kowalczyk,
    "S01:3": s01_owner_written,
    "S01:5": s01_technician_came,
    "S01:7": s01_owner_written,
    "S02:9": s02_sent_to_key_box,
    "S02:10": s02_got_in,
    "S03:2": s03_owner_written,
    "S03:4": s03_still_in_flat,
    "S03:5": s03_owner_written,
    "S04:2": s04_team_went,
    "S04:4": s04_called_bm,
    "S05:10": s05_not_told,
    "S06:5": s06_cleaner_in,
    "S06:6": s06_nothing_done,
    "S07:3": s07_other_apartment,
    "S08:5": s08_nothing_changed,
    "S10:3": s10_nothing_said,
    "S11:5": s11_called_pest,
    "S12:2": s12_offered_less,
    "S12:3": s12_nobody_answered,
    "S13:2": s13_came_with_dog,
}


async def holds(tx: Tx, services: Any, dedupe_key: str) -> bool:
    pred = PREDICATES.get(dedupe_key)
    if pred is None:
        return False
    return await pred(tx, services)


__all__ = ["PREDICATES", "holds"]
