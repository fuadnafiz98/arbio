"""Inventory service: scoped lookup, matching, stock holds, allocations, and CRUD."""

import re
from datetime import date, datetime
from typing import Any

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import Range
from sqlalchemy.exc import IntegrityError

from app.db.models import (
    ACTIVE_ALLOCATION_STATUSES,
    INVENTORY_CATEGORIES,
    INVENTORY_DELIVERY_MODES,
    INVENTORY_STATUSES,
    INVENTORY_TYPES,
    inventory_allocations,
    inventory_items,
    properties,
    reservations,
    units,
)
from app.db.session import Row, Tx
from app.ingest.goal_keys import slugify
from app.inventory.seed import aliases_for

# Items of the standard set a flat must have. Missing ones are restocked at once through
# the cleaning partner, without owner approval (HOW_WE_WORK 5.3 and 5.4). Only towels are
# seeded today; a bed linen item would get the slug below.
ESSENTIAL_SLUGS = {"extra_towels", "extra_bed_linen"}
MISSING_FLAG = "missing_item"


def is_restock(need: Row | dict[str, Any] | None, item: Row | dict[str, Any] | None) -> bool:
    """The guest says a standard item is missing and the match is its extra stock."""
    return bool(
        need
        and item
        and MISSING_FLAG in (need["flags"] or [])
        and item["slug"] in ESSENTIAL_SLUGS
        and item["inventory_type"] == "extra"
    )


_STOP_WORDS = {
    "a",
    "an",
    "the",
    "do",
    "does",
    "you",
    "have",
    "is",
    "are",
    "there",
    "any",
    "can",
    "could",
    "we",
    "i",
    "get",
    "need",
    "want",
    "please",
    "some",
    "more",
    "additional",
    "spare",
    "for",
    "in",
    "of",
    "to",
    "my",
    "our",
    "your",
    "this",
    "room",
    "flat",
    "apartment",
    "unit",
    "here",
    "available",
    "offer",
    "provide",
    "bring",
    "possible",
    "maybe",
    "also",
    "one",
    "two",
    "three",
    "four",
    "five",
    "haben",
    "sie",
    "gibt",
    "es",
    "ein",
    "eine",
    "einen",
    "noch",
    "bitte",
    "können",
    "wir",
    "ich",
    "brauchen",
    "brauche",
    "im",
    "zimmer",
    "wohnung",
    "mehr",
    "zusätzliche",
    "zusätzliches",
    "zusätzlichen",
}


class InventoryError(ValueError):
    """Domain error raised for invalid inventory operations or stock conflicts."""


def _stem(word: str) -> str:
    w = word.lower().strip()
    if len(w) > 4 and w.endswith("ies"):
        return w[:-3] + "y"
    if len(w) > 4 and w.endswith("es") and not w.endswith(("ses", "xes", "zes")):
        return w[:-1] if w.endswith(("les", "nes", "tes", "kes", "res")) else w[:-2]
    if len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
        return w[:-1]
    return w


def _tokens(text: str, *, drop_stop: bool = True) -> list[str]:
    raw = re.findall(r"[a-zäöüßàèéìòù0-9]+", (text or "").lower())
    out = []
    for w in raw:
        if drop_stop and w in _STOP_WORDS:
            continue
        out.append(_stem(w))
    return out


def _normalize_phrase(text: str) -> str:
    return " ".join(re.findall(r"[a-zäöüßàèéìòù0-9]+", (text or "").lower()))


async def unit_scopes(tx: Tx, unit_id: str | None) -> list[tuple[str, str]]:
    """Return ordered scope pairs from most specific to broadest: unit, building, property."""
    if not unit_id:
        return []
    unit = await tx.get(units, unit_id)
    if not unit:
        return [("unit", unit_id)]
    scopes: list[tuple[str, str]] = [("unit", unit_id)]
    if unit["building_id"]:
        scopes.append(("building", unit["building_id"]))
    if unit["property_id"]:
        scopes.append(("property", unit["property_id"]))
    return scopes


async def scope_clause_for_unit(tx: Tx, unit_id: str) -> Any:
    scopes = await unit_scopes(tx, unit_id)
    return sa.or_(
        *[
            sa.and_(inventory_items.c.scope_type == st, inventory_items.c.scope_id == sid)
            for st, sid in scopes
        ]
    )


async def item_in_unit_scope(tx: Tx, item: Row, unit_id: str | None) -> bool:
    if not unit_id:
        return True
    scopes = set(await unit_scopes(tx, unit_id))
    return (item["scope_type"], item["scope_id"]) in scopes


async def property_id_for_item(tx: Tx, item: Row, unit_id: str | None = None) -> str | None:
    if unit_id:
        u = await tx.get(units, unit_id)
        if u and u["property_id"]:
            return u["property_id"]
    if item["scope_type"] == "property":
        return item["scope_id"]
    if item["scope_type"] == "unit":
        u = await tx.get(units, item["scope_id"])
        return u["property_id"] if u else None
    if item["scope_type"] == "building":
        b = await tx.get(properties, item["scope_id"])
        if b and b["parent_pms_id"]:
            p = await tx.first(tx.select(properties, properties.c.pms_id == b["parent_pms_id"]))
            return p["resource_id"] if p else None
    return None


async def effective_available(
    tx: Tx,
    item: Row,
    *,
    nights_from: date | None = None,
    nights_to: date | None = None,
    ignore_allocation_id: int | None = None,
) -> int:
    """Available quantity, respecting date-range overlaps for reusable items."""
    if item["status"] != "available":
        return 0
    if item["category"] == "reusable" and nights_from and nights_to and nights_to > nights_from:
        rng = Range(nights_from, nights_to, bounds="[)")
        where = [
            inventory_allocations.c.item_id == item["id"],
            inventory_allocations.c.status.in_(ACTIVE_ALLOCATION_STATUSES),
            sa.or_(
                inventory_allocations.c.nights.is_(None),
                inventory_allocations.c.nights.op("&&")(rng),
            ),
        ]
        if ignore_allocation_id:
            where.append(inventory_allocations.c.id != ignore_allocation_id)
        rows = await tx.all(tx.select(inventory_allocations, *where))
        used = sum(int(r["quantity"] or 0) for r in rows)
        return max(0, int(item["quantity_total"]) - used)
    if ignore_allocation_id:
        alloc = await tx.get(inventory_allocations, ignore_allocation_id)
        if (
            alloc
            and alloc["item_id"] == item["id"]
            and alloc["status"] in ACTIVE_ALLOCATION_STATUSES
        ):
            return min(
                int(item["quantity_total"]),
                int(item["quantity_available"]) + int(alloc["quantity"]),
            )
    return max(0, int(item["quantity_available"]))


def item_view(item: Row, *, effective_qty: int | None = None) -> dict[str, Any]:
    avail = int(item["quantity_available"]) if effective_qty is None else int(effective_qty)
    return {
        "id": item["id"],
        "scope_type": item["scope_type"],
        "scope_id": item["scope_id"],
        "inventory_type": item["inventory_type"],
        "name": item["name"],
        "slug": item["slug"],
        "aliases": list(item["aliases"] or []),
        "category": item["category"],
        "quantity_total": int(item["quantity_total"]),
        "quantity_available": avail,
        "status": item["status"],
        "location": item["location"],
        "instructions": item["instructions"],
        "delivery_mode": item["delivery_mode"],
        "requires_approval": bool(item["requires_approval"]),
        "fee_eur": float(item["fee_eur"]) if item["fee_eur"] is not None else None,
        "notes": item["notes"],
        "source": item["source"],
    }


def allocation_view(alloc: Row, *, item: Row | None = None) -> dict[str, Any]:
    rng = alloc["nights"]
    return {
        "id": alloc["id"],
        "item_id": alloc["item_id"],
        "item_name": item["name"] if item else None,
        "inventory_type": item["inventory_type"] if item else None,
        "case_id": alloc["case_id"],
        "need_id": alloc["need_id"],
        "reservation_id": alloc["reservation_id"],
        "unit_id": alloc["unit_id"],
        "quantity": int(alloc["quantity"]),
        "status": alloc["status"],
        "nights": (
            {"from": rng.lower.isoformat(), "to": rng.upper.isoformat()}
            if rng and rng.lower and rng.upper
            else None
        ),
        "decision_ticket_id": alloc["decision_ticket_id"],
        "delivery_ticket_id": alloc["delivery_ticket_id"],
        "fee_eur": float(alloc["fee_eur"]) if alloc["fee_eur"] is not None else None,
        "note": alloc["note"],
        "created_at": alloc["created_at"].isoformat() if alloc["created_at"] else None,
        "released_at": alloc["released_at"].isoformat() if alloc["released_at"] else None,
    }


async def list_inventory(
    tx: Tx,
    *,
    unit_id: str | None = None,
    property_id: str | None = None,
    building_id: str | None = None,
    inventory_type: str | None = None,
    status: str | None = None,
    nights_from: date | None = None,
    nights_to: date | None = None,
) -> list[dict[str, Any]]:
    where: list[Any] = []
    if unit_id:
        where.append(await scope_clause_for_unit(tx, unit_id))
    elif building_id:
        where.append(
            sa.and_(
                inventory_items.c.scope_type == "building",
                inventory_items.c.scope_id == building_id,
            )
        )
    elif property_id:
        unit_ids = list(
            await tx.scalars(
                tx.select_cols(units, units.c.resource_id).where(units.c.property_id == property_id)
            )
        )
        bld_ids = list(
            await tx.scalars(
                tx.select_cols(units, sa.distinct(units.c.building_id)).where(
                    units.c.property_id == property_id, units.c.building_id.isnot(None)
                )
            )
        )
        clauses = [
            sa.and_(
                inventory_items.c.scope_type == "property",
                inventory_items.c.scope_id == property_id,
            )
        ]
        if bld_ids:
            clauses.append(
                sa.and_(
                    inventory_items.c.scope_type == "building",
                    inventory_items.c.scope_id.in_(bld_ids),
                )
            )
        if unit_ids:
            clauses.append(
                sa.and_(
                    inventory_items.c.scope_type == "unit",
                    inventory_items.c.scope_id.in_(unit_ids),
                )
            )
        where.append(sa.or_(*clauses))
    if inventory_type:
        where.append(inventory_items.c.inventory_type == inventory_type)
    if status:
        where.append(inventory_items.c.status == status)
    rows = await tx.all(
        tx.select(inventory_items, *where).order_by(
            inventory_items.c.inventory_type.desc(),  # in_room before extra
            inventory_items.c.scope_type.desc(),  # unit before property/building
            inventory_items.c.name,
            inventory_items.c.id,
        )
    )
    out = []
    for r in rows:
        qty = await effective_available(tx, r, nights_from=nights_from, nights_to=nights_to)
        out.append(item_view(r, effective_qty=qty))
    return out


def _score_match(query: str, item: Row) -> float:
    q_norm = _normalize_phrase(query)
    if not q_norm:
        return 0.0
    q_tokens = set(_tokens(query, drop_stop=True))
    q_all = set(_tokens(query, drop_stop=False))
    if not q_tokens:
        q_tokens = q_all

    name_norm = _normalize_phrase(item["name"])
    slug_norm = item["slug"].replace("_", " ")
    candidates = [name_norm, slug_norm] + [_normalize_phrase(a) for a in (item["aliases"] or [])]
    candidates = [c for c in candidates if c]

    best = 0.0
    for cand in candidates:
        if q_norm == cand:
            best = max(best, 1.0)
            continue
        # Whole-word phrase containment in the guest's question (e.g. "extra towels" in "do you have extra towels?")
        if len(cand) >= 3 and re.search(rf"(?<!\w){re.escape(cand)}(?!\w)", q_norm):
            best = max(best, 0.92 + min(0.06, len(cand.split()) * 0.02))
            continue
        if len(q_norm) >= 3 and re.search(rf"(?<!\w){re.escape(q_norm)}(?!\w)", cand):
            best = max(best, 0.85)
            continue
        c_tokens = set(_tokens(cand, drop_stop=True)) or set(_tokens(cand, drop_stop=False))
        if not c_tokens or not q_tokens:
            continue
        overlap = c_tokens & q_tokens
        if not overlap:
            continue
        # Require non-generic overlap (not solely "extra").
        meaningful = overlap - {"extra"}
        if not meaningful:
            continue
        recall_c = len(meaningful) / max(1, len(c_tokens - {"extra"}) or len(c_tokens))
        recall_q = len(meaningful) / max(1, len(q_tokens - {"extra"}) or len(q_tokens))
        score = 0.55 * recall_c + 0.30 * recall_q
        if "extra" in q_all and "extra" in c_tokens:
            score += 0.05
        best = max(best, score)
    return round(best, 4)


async def check_inventory(
    tx: Tx,
    *,
    unit_id: str,
    query: str | None = None,
    quantity: int = 1,
    inventory_type: str | None = None,
    nights_from: date | None = None,
    nights_to: date | None = None,
) -> dict[str, Any]:
    """Check unit + building + property inventory for a requested item (or list all)."""
    where: list[Any] = [await scope_clause_for_unit(tx, unit_id)]
    if inventory_type:
        where.append(inventory_items.c.inventory_type == inventory_type)
    rows = await tx.all(tx.select(inventory_items, *where).order_by(inventory_items.c.id))

    enriched: list[tuple[Row, int]] = []
    for r in rows:
        qty = await effective_available(tx, r, nights_from=nights_from, nights_to=nights_to)
        enriched.append((r, qty))

    if not query or not query.strip():
        return {
            "match_status": "listed",
            "query": None,
            "requested_quantity": quantity,
            "matched_item": None,
            "matches": [],
            "items": [item_view(r, effective_qty=q) for r, q in enriched],
        }

    scored: list[tuple[float, int, Row, int]] = []
    scope_rank = {"unit": 0, "building": 1, "property": 2}
    for r, qty in enriched:
        s = _score_match(query, r)
        if s >= 0.45:
            scored.append((s, scope_rank.get(r["scope_type"], 3), r, qty))

    if not scored:
        return {
            "match_status": "not_found",
            "query": query,
            "requested_quantity": quantity,
            "matched_item": None,
            "matches": [],
            "items": [item_view(r, effective_qty=q) for r, q in enriched],
        }

    # Pick best actionable match:
    # 1. Available in_room item (with enough quantity) wins first so the agent answers directly.
    # 2. Available extra item (with enough quantity) wins next so the agent requests approval.
    # 3. Otherwise report out_of_order or out_of_stock from the highest-scoring match.
    top_score = max(s for s, _, _, _ in scored)
    close = [x for x in scored if x[0] >= top_score - 0.15]

    in_room_ok = sorted(
        [
            x
            for x in close
            if x[2]["inventory_type"] == "in_room"
            and x[2]["status"] == "available"
            and x[3] >= quantity
        ],
        key=lambda x: (-x[0], x[1], x[2]["id"]),
    )
    extra_ok = sorted(
        [
            x
            for x in close
            if x[2]["inventory_type"] == "extra"
            and x[2]["status"] == "available"
            and x[3] >= quantity
        ],
        key=lambda x: (-x[0], x[1], x[2]["id"]),
    )
    out_of_order = sorted(
        [x for x in close if x[2]["status"] == "out_of_order"],
        key=lambda x: (-x[0], x[1], x[2]["id"]),
    )
    all_sorted = sorted(scored, key=lambda x: (-x[0], x[1], x[2]["id"]))

    if in_room_ok:
        chosen_row, chosen_qty = in_room_ok[0][2], in_room_ok[0][3]
        match_status = "in_room_available"
    elif extra_ok:
        chosen_row, chosen_qty = extra_ok[0][2], extra_ok[0][3]
        match_status = "extra_available"
    elif out_of_order:
        chosen_row, chosen_qty = out_of_order[0][2], out_of_order[0][3]
        match_status = "out_of_order"
    else:
        chosen_row, chosen_qty = all_sorted[0][2], all_sorted[0][3]
        # A fixed feature the flat does not have (for example no lift) is not "out of stock".
        match_status = "unavailable" if chosen_row["status"] == "unavailable" else "out_of_stock"

    matches = [{**item_view(r, effective_qty=q), "score": s} for s, _, r, q in all_sorted[:6]]
    return {
        "match_status": match_status,
        "query": query,
        "requested_quantity": quantity,
        "matched_item": item_view(chosen_row, effective_qty=chosen_qty),
        "matches": matches,
    }


async def place_hold(
    tx: Tx,
    *,
    item_id: int,
    quantity: int,
    case_id: int | None = None,
    need_id: int | None = None,
    reservation_id: str | None = None,
    unit_id: str | None = None,
    decision_ticket_id: int | None = None,
    note: str | None = None,
    now: datetime | None = None,
) -> Row:
    """Atomically hold ``quantity`` of an inventory item while approval/fulfillment is pending."""
    if quantity <= 0:
        raise InventoryError("Quantity must be at least 1")
    item = await tx.first(
        tx.select(inventory_items, inventory_items.c.id == item_id).with_for_update()
    )
    if item is None:
        raise InventoryError(f"Unknown inventory item {item_id}")
    if item["status"] != "available":
        raise InventoryError(f"{item['name']} is currently {item['status'].replace('_', ' ')}")
    if unit_id and not await item_in_unit_scope(tx, item, unit_id):
        raise InventoryError(f"{item['name']} is not available for flat {unit_id}")

    nights_from = nights_to = None
    nights_range = None
    if reservation_id and item["category"] == "reusable":
        rsv = await tx.get(reservations, reservation_id)
        if rsv and rsv["arrival_date"] and rsv["departure_date"]:
            nights_from, nights_to = rsv["arrival_date"], rsv["departure_date"]
            nights_range = Range(nights_from, nights_to, bounds="[)")

    avail = await effective_available(tx, item, nights_from=nights_from, nights_to=nights_to)
    if avail < quantity:
        raise InventoryError(
            f"Not enough stock for {item['name']} (requested {quantity}, available {avail})"
        )

    new_avail = max(0, int(item["quantity_available"]) - quantity)
    ts = now or datetime.now().astimezone()
    await tx.set(inventory_items, item["id"], quantity_available=new_avail, updated_at=ts)
    return await tx.insert(
        inventory_allocations,
        {
            "item_id": item["id"],
            "case_id": case_id,
            "need_id": need_id,
            "reservation_id": reservation_id,
            "unit_id": unit_id,
            "quantity": quantity,
            "status": "held",
            "nights": nights_range,
            "decision_ticket_id": decision_ticket_id,
            "fee_eur": item["fee_eur"],
            "note": note,
            "created_at": ts,
            "updated_at": ts,
        },
    )


async def link_decision_ticket(tx: Tx, allocation_id: int, decision_ticket_id: int) -> Row | None:
    return await tx.set(
        inventory_allocations,
        allocation_id,
        decision_ticket_id=decision_ticket_id,
    )


async def commit_allocation(
    tx: Tx,
    allocation_id: int,
    *,
    decision_ticket_id: int | None = None,
    delivery_ticket_id: int | None = None,
    approved_quantity: int | None = None,
    fee_eur: float | None = None,
    note: str | None = None,
    mark_fulfilled: bool = False,
    now: datetime | None = None,
) -> Row:
    """Confirm a held allocation after approval (adjusting stock if partially approved)."""
    alloc = await tx.first(
        tx.select(
            inventory_allocations, inventory_allocations.c.id == allocation_id
        ).with_for_update()
    )
    if alloc is None:
        raise InventoryError(f"Unknown allocation {allocation_id}")
    if alloc["status"] in ("approved", "fulfilled"):
        return alloc
    if alloc["status"] != "held":
        raise InventoryError(f"Allocation {allocation_id} is {alloc['status']}, not held")

    item = await tx.first(
        tx.select(inventory_items, inventory_items.c.id == alloc["item_id"]).with_for_update()
    )
    if item is None:
        raise InventoryError("Inventory item no longer exists")
    if item["status"] != "available":
        raise InventoryError(f"{item['name']} is no longer available ({item['status']})")

    ts = now or datetime.now().astimezone()
    qty = int(alloc["quantity"])
    if approved_quantity is not None and 0 < approved_quantity < qty:
        diff = qty - approved_quantity
        restored = min(int(item["quantity_total"]), int(item["quantity_available"]) + diff)
        await tx.set(inventory_items, item["id"], quantity_available=restored, updated_at=ts)
        qty = approved_quantity

    new_status = "fulfilled" if mark_fulfilled else "approved"
    updated = await tx.set(
        inventory_allocations,
        alloc["id"],
        quantity=qty,
        status=new_status,
        decision_ticket_id=decision_ticket_id or alloc["decision_ticket_id"],
        delivery_ticket_id=delivery_ticket_id or alloc["delivery_ticket_id"],
        fee_eur=fee_eur if fee_eur is not None else alloc["fee_eur"],
        note=note if note is not None else alloc["note"],
        updated_at=ts,
    )
    assert updated is not None
    return updated


async def release_allocation(
    tx: Tx,
    allocation_id: int,
    *,
    new_status: str = "released",
    reason: str | None = None,
    now: datetime | None = None,
) -> Row | None:
    """Release a held/approved/fulfilled allocation and restore stock idempotently."""
    alloc = await tx.first(
        tx.select(
            inventory_allocations, inventory_allocations.c.id == allocation_id
        ).with_for_update()
    )
    if alloc is None:
        return None
    if alloc["status"] not in ACTIVE_ALLOCATION_STATUSES:
        return alloc
    item = await tx.first(
        tx.select(inventory_items, inventory_items.c.id == alloc["item_id"]).with_for_update()
    )
    ts = now or datetime.now().astimezone()
    if item is not None:
        # Consumables already fulfilled are consumed (do not restore unless explicitly cancelled/released from held).
        should_restore = (
            alloc["status"] == "held"
            or item["category"] != "consumable"
            or new_status
            in (
                "rejected",
                "expired",
                "released",
            )
        )
        if should_restore and not (
            alloc["status"] == "fulfilled" and item["category"] == "consumable"
        ):
            restored = min(
                int(item["quantity_total"]),
                int(item["quantity_available"]) + int(alloc["quantity"]),
            )
            await tx.set(inventory_items, item["id"], quantity_available=restored, updated_at=ts)
    note = f"{alloc['note']}; {reason}" if alloc["note"] and reason else (reason or alloc["note"])
    return await tx.set(
        inventory_allocations,
        alloc["id"],
        status=new_status,
        note=note,
        released_at=ts,
        updated_at=ts,
    )


async def release_for_decision(
    tx: Tx,
    decision_ticket_id: int,
    *,
    new_status: str = "rejected",
    reason: str | None = None,
    now: datetime | None = None,
) -> list[Row]:
    rows = await tx.all(
        tx.select(
            inventory_allocations,
            inventory_allocations.c.decision_ticket_id == decision_ticket_id,
            inventory_allocations.c.status == "held",
        )
    )
    released = []
    for r in rows:
        out = await release_allocation(tx, r["id"], new_status=new_status, reason=reason, now=now)
        if out:
            released.append(out)
    return released


async def return_stay_reusables(tx: Tx, reservation_id: str, *, now: datetime) -> list[Row]:
    """Release reusable allocations when a guest checks out or cancels."""
    rows = await tx.all(
        tx.select(
            inventory_allocations,
            inventory_allocations.c.reservation_id == reservation_id,
            inventory_allocations.c.status.in_(ACTIVE_ALLOCATION_STATUSES),
        )
    )
    returned = []
    for r in rows:
        item = await tx.get(inventory_items, r["item_id"])
        if not item:
            continue
        if r["status"] == "held":
            out = await release_allocation(
                tx, r["id"], new_status="expired", reason="stay ended", now=now
            )
            if out:
                returned.append(out)
        elif item["category"] == "reusable":
            out = await release_allocation(
                tx, r["id"], new_status="returned", reason="returned at checkout", now=now
            )
            if out:
                returned.append(out)
    return returned


# --------------------------------------------------------------------------- CRUD helpers


async def create_item(tx: Tx, data: dict[str, Any], *, now: datetime) -> Row:
    inv_type = data["inventory_type"]
    if inv_type not in INVENTORY_TYPES:
        raise InventoryError(f"inventory_type must be one of {INVENTORY_TYPES}")
    status = data.get("status") or "available"
    if status not in INVENTORY_STATUSES:
        raise InventoryError(f"status must be one of {INVENTORY_STATUSES}")
    category = data.get("category") or (
        "consumable" if "towel" in data["name"].lower() else "reusable"
    )
    if category not in INVENTORY_CATEGORIES:
        raise InventoryError(f"category must be one of {INVENTORY_CATEGORIES}")
    delivery_mode = data.get("delivery_mode") or (
        "in_room" if inv_type == "in_room" else "staff_delivery"
    )
    if delivery_mode not in INVENTORY_DELIVERY_MODES:
        raise InventoryError(f"delivery_mode must be one of {INVENTORY_DELIVERY_MODES}")

    name = data["name"].strip()
    slug = slugify(data.get("slug") or name).replace("-", "_")
    total = int(data.get("quantity_total", 1))
    available = int(data.get("quantity_available", total))
    if total < 0 or available < 0 or available > total:
        raise InventoryError("quantity_available must be between 0 and quantity_total")

    raw_aliases = list(data.get("aliases") or [])
    merged_aliases = list(
        dict.fromkeys(aliases_for(name, slug) + [a.strip().lower() for a in raw_aliases if a])
    )
    req_approval = (
        bool(data["requires_approval"])
        if data.get("requires_approval") is not None
        else (inv_type == "extra")
    )

    existing = await tx.first(
        tx.select(
            inventory_items,
            inventory_items.c.scope_type == data["scope_type"],
            inventory_items.c.scope_id == data["scope_id"],
            inventory_items.c.slug == slug,
            inventory_items.c.inventory_type == inv_type,
        )
    )
    if existing:
        raise InventoryError(
            f"Inventory item '{name}' ({inv_type}) already exists for {data['scope_type']}:{data['scope_id']}"
        )

    try:
        async with tx.conn.begin_nested():
            return await tx.insert(
                inventory_items,
                {
                    "scope_type": data["scope_type"],
                    "scope_id": data["scope_id"],
                    "inventory_type": inv_type,
                    "name": name,
                    "slug": slug,
                    "aliases": merged_aliases,
                    "category": category,
                    "quantity_total": total,
                    "quantity_available": available,
                    "status": status,
                    "location": data.get("location"),
                    "instructions": data.get("instructions"),
                    "delivery_mode": delivery_mode,
                    "requires_approval": req_approval,
                    "fee_eur": data.get("fee_eur"),
                    "notes": data.get("notes"),
                    "source": data.get("source") or "manual",
                    "created_at": now,
                    "updated_at": now,
                },
            )
    except IntegrityError as exc:
        raise InventoryError(
            f"Inventory item '{name}' ({inv_type}) already exists for {data['scope_type']}:{data['scope_id']}"
        ) from exc


async def update_item(tx: Tx, item_id: int, patch: dict[str, Any], *, now: datetime) -> Row | None:
    item = await tx.first(
        tx.select(inventory_items, inventory_items.c.id == item_id).with_for_update()
    )
    if item is None:
        return None
    updates: dict[str, Any] = {"updated_at": now}
    for key in (
        "name",
        "inventory_type",
        "category",
        "status",
        "location",
        "instructions",
        "delivery_mode",
        "requires_approval",
        "fee_eur",
        "notes",
        "aliases",
    ):
        if key in patch and patch[key] is not None:
            updates[key] = patch[key]
    if "inventory_type" in updates and updates["inventory_type"] not in INVENTORY_TYPES:
        raise InventoryError(f"Invalid inventory_type {updates['inventory_type']}")
    if "status" in updates and updates["status"] not in INVENTORY_STATUSES:
        raise InventoryError(f"Invalid status {updates['status']}")
    if "category" in updates and updates["category"] not in INVENTORY_CATEGORIES:
        raise InventoryError(f"Invalid category {updates['category']}")
    if "delivery_mode" in updates and updates["delivery_mode"] not in INVENTORY_DELIVERY_MODES:
        raise InventoryError(f"Invalid delivery_mode {updates['delivery_mode']}")

    total = (
        int(patch["quantity_total"])
        if patch.get("quantity_total") is not None
        else int(item["quantity_total"])
    )
    avail = (
        int(patch["quantity_available"])
        if patch.get("quantity_available") is not None
        else int(item["quantity_available"])
    )
    if "quantity_delta" in patch and patch["quantity_delta"] is not None:
        delta = int(patch["quantity_delta"])
        avail = max(0, avail + delta)
        if avail > total:
            total = avail
    if total < 0 or avail < 0 or avail > total:
        raise InventoryError("quantity_available must be between 0 and quantity_total")
    updates["quantity_total"] = total
    updates["quantity_available"] = avail
    try:
        async with tx.conn.begin_nested():
            return await tx.set(inventory_items, item_id, **updates)
    except IntegrityError as exc:
        raise InventoryError(
            "An inventory item with that scope, slug, and inventory_type already exists"
        ) from exc
