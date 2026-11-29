"""Inventory tools: live stock check (read) and extra-item approval/fulfillment (change)."""

from datetime import timedelta
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.db.models import inventory_allocations, inventory_items, reservations, units
from app.db.session import Tx
from app.gate.hard_rules import stay_live_at
from app.inventory import service as inv_service
from app.inventory.service import InventoryError
from app.tools.registry import ToolCtx, ToolError, registry


def _unit_of(ctx: ToolCtx, unit_id: str | None) -> str | None:
    if unit_id:
        return unit_id
    if ctx.case and ctx.case["unit_id"]:
        return ctx.case["unit_id"]
    if ctx.fault and ctx.fault["scope"] == "unit":
        return ctx.fault["scope_id"]
    return None


# A missing standard item is restocked for at most one set per guest; more is an extra.
RESTOCK_CAP = 4
DELIVERY_WINDOW = timedelta(hours=3)


async def _restock(ctx: ToolCtx, tx: Tx, item: Any, quantity: int) -> bool:
    """A standard item the guest says is missing: restocked without owner approval."""
    if not inv_service.is_restock(ctx.need, item):
        return False
    rid = ctx.case["reservation_id"] if ctx.case else None
    rsv = await tx.get(reservations, rid) if rid else None
    cap = int(rsv["num_guests"]) if rsv and rsv["num_guests"] else RESTOCK_CAP
    return quantity <= cap


def _restock_label(name: str) -> str:
    clean = (name or "item").strip()
    return clean[6:] if clean.lower().startswith("extra ") else clean


class CheckInventory(BaseModel):
    query: str | None = Field(
        None,
        description="Item name or guest request (e.g. 'extra towels', 'baby cot', 'hair dryer'). Omit to list all inventory.",
    )
    unit_id: str | None = None
    quantity: int = Field(1, ge=1, le=20)
    inventory_type: Literal["in_room", "extra"] | None = None


@registry.register(
    "check_inventory",
    CheckInventory,
    description=(
        "Check live room and extra property inventory for a flat, including building "
        "features such as the lift: ask it before answering whether something is there. "
        "Returns match_status: 'in_room_available' (already in room; tell guest where), "
        "'extra_available' (not in room; call request_extra_inventory), "
        "'missing_restock' (a standard item such as towels is missing from the flat; call "
        "request_extra_inventory, it is restocked at once without owner approval), "
        "'out_of_order', 'out_of_stock', 'unavailable' (the flat or building does not have "
        "it, e.g. no lift; see notes), or 'not_found' (no record: find out, do not guess)."
    ),
    group="reads",
)
async def check_inventory(ctx: ToolCtx, tx: Tx, args: CheckInventory) -> dict[str, Any]:
    uid = _unit_of(ctx, args.unit_id)
    if not uid:
        raise ToolError("No unit given")
    nights_from = nights_to = None
    if ctx.case and ctx.case["reservation_id"]:
        rsv = await tx.get(reservations, ctx.case["reservation_id"])
        if rsv:
            nights_from, nights_to = rsv["arrival_date"], rsv["departure_date"]
    out = await inv_service.check_inventory(
        tx,
        unit_id=uid,
        query=args.query,
        quantity=args.quantity,
        inventory_type=args.inventory_type,
        nights_from=nights_from,
        nights_to=nights_to,
    )
    matched = out.get("matched_item")
    if out.get("match_status") == "extra_available" and await _restock(
        ctx, tx, matched, args.quantity
    ):
        out["match_status"] = "missing_restock"
        out["matched_item"] = {**matched, "requires_approval": False}
    return out


class RequestExtraInventory(BaseModel):
    item_id: int = Field(..., description="ID of the extra inventory item from check_inventory")
    quantity: int = Field(1, ge=1, le=20)
    unit_id: str | None = None
    reservation_id: str | None = None
    note: str | None = None
    allocation_id: int | None = Field(
        None, description="Existing hold allocation id (filled automatically on resume)"
    )
    owner_consent_ticket_id: int | None = Field(
        None,
        description="Approved owner_consent decision ticket id (filled automatically on resume)",
    )
    decision_ticket_id: int | None = None


async def _perm_extra(
    ctx: ToolCtx, tx: Tx, args: RequestExtraInventory
) -> tuple[dict[str, Any], dict[str, Any]]:
    item = await tx.get(inventory_items, args.item_id)
    uid = _unit_of(ctx, args.unit_id)
    prop_id = await inv_service.property_id_for_item(tx, item, uid) if item else None
    resource: dict[str, Any] = {}
    if prop_id:
        resource["property_id"] = prop_id
    if uid:
        resource["unit_id"] = uid
    context: dict[str, Any] = {
        "inventory_item_id": args.item_id,
        "inventory_type": item["inventory_type"] if item else None,
        "requires_approval": (
            bool(item["requires_approval"]) and not await _restock(ctx, tx, item, args.quantity)
            if item
            else True
        ),
        "quantity": args.quantity,
        "fee_eur": float(item["fee_eur"]) if item and item["fee_eur"] is not None else 0.0,
        "owner_consent_ticket_id": args.owner_consent_ticket_id,
        "decision_ticket_id": args.decision_ticket_id or args.owner_consent_ticket_id,
    }
    return resource, context


async def _decision_extra(
    ctx: ToolCtx, tx: Tx, args: RequestExtraInventory, answer: Any
) -> dict[str, Any]:
    item = await tx.get(inventory_items, args.item_id)
    if item is None:
        raise ToolError(f"Unknown inventory item {args.item_id}")
    uid = _unit_of(ctx, args.unit_id)
    unit = await tx.get(units, uid) if uid else None
    unit_name = unit["name"] if unit else (uid or "the flat")
    prop_id = await inv_service.property_id_for_item(tx, item, uid)
    rsv_id = args.reservation_id or (ctx.case["reservation_id"] if ctx.case else None)

    # Place a stock hold immediately so another guest cannot claim the last item while waiting.
    try:
        hold = await inv_service.place_hold(
            tx,
            item_id=item["id"],
            quantity=args.quantity,
            case_id=ctx.case_id,
            need_id=ctx.need["id"] if ctx.need else None,
            reservation_id=rsv_id,
            unit_id=uid,
            note=args.note,
            now=ctx.now(),
        )
    except InventoryError as exc:
        raise ToolError(str(exc)) from exc

    # Never include guest PII in property owner consent tickets.
    delivery = (item["delivery_mode"] or "staff_delivery").replace("_", " ")
    loc = f" from {item['location']}" if item["location"] else ""
    fee_txt = f" (fee: {float(item['fee_eur']):.0f} EUR)" if item["fee_eur"] else ""
    label = item["name"] if item["name"].lower().startswith("extra ") else f"extra {item['name']}"
    title = f"Approve {label} (x{args.quantity}) for {unit_name}"
    question = f"May we offer {args.quantity}x {label}{loc} for {unit_name}{fee_txt}?"
    why = f"Guest requested {label} ({delivery}); stock is currently held pending owner approval."
    decide_by = ctx.now() + timedelta(hours=2)

    spec: dict[str, Any] = {
        "kind": "owner_consent",
        "title": title,
        "question": question,
        "why": why,
        "decide_by": decide_by,
        "unit_id": uid,
        "reservation_id": rsv_id,
        "extra": {
            "inventory_item_id": item["id"],
            "inventory_item_name": item["name"],
            "inventory_quantity": args.quantity,
            "allocation_id": hold["id"],
            "delivery_mode": item["delivery_mode"],
            "location": item["location"],
            "fee_eur": float(item["fee_eur"]) if item["fee_eur"] is not None else None,
        },
    }
    if item["fee_eur"]:
        spec["amount_eur"] = float(item["fee_eur"])
    if prop_id:
        spec["property_ids"] = [prop_id]
    return spec


@registry.register(
    "request_extra_inventory",
    RequestExtraInventory,
    description=(
        "Request an extra inventory item (not in the room) for the guest. "
        "Places a stock hold and asks the property owner for approval when required. "
        "A missing standard item (match_status 'missing_restock') is restocked at once. "
        "Once approved, commits the stock allocation and arranges self-pickup or staff delivery."
    ),
    group="resources",
    permission=_perm_extra,
    decision=_decision_extra,
)
async def request_extra_inventory(
    ctx: ToolCtx, tx: Tx, args: RequestExtraInventory
) -> dict[str, Any]:
    item = await tx.get(inventory_items, args.item_id)
    if item is None:
        raise ToolError(f"Unknown inventory item {args.item_id}")
    uid = _unit_of(ctx, args.unit_id)
    if not uid:
        raise ToolError("No unit given")
    if not await inv_service.item_in_unit_scope(tx, item, uid):
        raise ToolError(f"{item['name']} is not scoped to flat {uid}")
    if item["inventory_type"] != "extra":
        raise ToolError(
            f"{item['name']} is already an in-room item (location: {item['location'] or 'in the flat'}); no approval needed"
        )
    rsv_id = args.reservation_id or (ctx.case["reservation_id"] if ctx.case else None)
    now = ctx.now()
    restock = not args.owner_consent_ticket_id and await _restock(ctx, tx, item, args.quantity)

    # Locate existing hold (created when owner_consent ticket was opened) or place one now.
    alloc = None
    if args.allocation_id:
        alloc = await tx.get(inventory_allocations, args.allocation_id)
    if alloc is None and args.owner_consent_ticket_id:
        alloc = await tx.first(
            tx.select(
                inventory_allocations,
                inventory_allocations.c.decision_ticket_id == args.owner_consent_ticket_id,
                inventory_allocations.c.status == "held",
            )
        )
    try:
        if alloc is None:
            alloc = await inv_service.place_hold(
                tx,
                item_id=item["id"],
                quantity=args.quantity,
                case_id=ctx.case_id,
                need_id=ctx.need["id"] if ctx.need else None,
                reservation_id=rsv_id,
                unit_id=uid,
                decision_ticket_id=args.owner_consent_ticket_id,
                note=args.note,
                now=now,
            )
        # Check for owner note / approved quantity on the resumed decision ticket.
        owner_note = None
        approved_qty = args.quantity
        if ctx.resumed_ticket and isinstance(ctx.resumed_ticket["result"], dict):
            owner_note = ctx.resumed_ticket["result"].get("note")
            if ctx.resumed_ticket["result"].get("approved_quantity"):
                approved_qty = int(ctx.resumed_ticket["result"]["approved_quantity"])

        delivery_ticket_id: int | None = None
        needs_entry_consent = False
        delivery_mode = item["delivery_mode"] or "staff_delivery"

        if delivery_mode == "staff_delivery":
            delivery_ticket_id, needs_entry_consent = await _create_delivery_ticket(
                ctx, tx, item, uid, rsv_id, approved_qty, restock=restock
            )

        committed = await inv_service.commit_allocation(
            tx,
            alloc["id"],
            decision_ticket_id=args.owner_consent_ticket_id,
            delivery_ticket_id=delivery_ticket_id,
            approved_quantity=approved_qty,
            note=owner_note or args.note,
            mark_fulfilled=(delivery_mode == "self_pickup"),
            now=now,
        )
    except InventoryError as exc:
        raise ToolError(str(exc)) from exc

    return {
        "allocation_id": committed["id"],
        "item_id": item["id"],
        "item_name": item["name"],
        "quantity": int(committed["quantity"]),
        "allocation_status": committed["status"],
        "delivery_mode": delivery_mode,
        "location": item["location"],
        "instructions": item["instructions"],
        "fee_eur": float(committed["fee_eur"]) if committed["fee_eur"] is not None else None,
        "delivery_ticket_id": delivery_ticket_id,
        "needs_entry_consent": needs_entry_consent,
        "owner_consent_ticket_id": args.owner_consent_ticket_id,
        "owner_note": owner_note,
        "restock": restock,
        "deliver_by": (now + DELIVERY_WINDOW).isoformat() if delivery_ticket_id else None,
    }


async def _create_delivery_ticket(
    ctx: ToolCtx,
    tx: Tx,
    item: Any,
    unit_id: str,
    reservation_id: str | None,
    quantity: int,
    *,
    restock: bool = False,
) -> tuple[int, bool]:
    """Create a staff/cleaner delivery ticket, holding for guest entry consent if flat is occupied."""
    from app.tickets import service as ticket_service
    from app.vendors import match as vendor_match
    from app.vendors import store as vendor_store

    now = ctx.now()
    unit = await tx.get(units, unit_id)
    unit_name = unit["name"] if unit else unit_id
    occupied = await stay_live_at(tx, unit_id, now) is not None

    found = await vendor_match.find_vendors(
        tx,
        ctx.services,
        trade="cleaning",
        skills=[],
        unit_id=unit_id,
        window_from=now,
        window_to=now + timedelta(hours=8),
    )
    candidates = found.get("candidates") or []
    loc_line = f"Pick up from: {item['location']}." if item["location"] else ""
    if restock:
        what = _restock_label(item["name"])
        title = f"Restock {quantity}x {what} in {unit_name}"
        body = (
            f"The guest reports {what} missing from the standard set in {unit_name}. "
            f"Bring {quantity}x {what} now; no owner approval needed. {loc_line}"
        ).strip()
    else:
        title = f"Deliver {quantity}x extra {item['name']} to {unit_name}"
        body = f"Property owner approved {quantity}x extra {item['name']} for {unit_name}. {loc_line}".strip()
    goal_key = f"inventory:{reservation_id or unit_id}:{item['slug']}:deliver:{ctx.need['id'] if ctx.need else item['id']}"

    if candidates:
        top = candidates[0]
        status = "on_hold" if occupied else "offered"
        brief: dict[str, Any] = {
            "body": body,
            "inventory_item_id": item["id"],
            "quantity": quantity,
        }
        if occupied:
            brief["waiting_for"] = "guest consent to enter"
        t, _ = await ticket_service.create(
            tx,
            ctx.services,
            type="job",
            title=title,
            brief=brief,
            owner_type="vendor",
            owner_ref=str(top["vendor_id"]),
            trade="cleaning",
            vendor_reason="inventory delivery",
            candidates=candidates[:5],
            case_id=ctx.case_id,
            need_id=ctx.need["id"] if ctx.need else None,
            unit_id=unit_id,
            reservation_id=reservation_id,
            due_at=now + DELIVERY_WINDOW,
            answer_by=(now + timedelta(minutes=30)) if not occupied else None,
            goal_key=goal_key,
            proof_type="photo",
            status=status,
        )
        return int(t["id"]), occupied

    team = await vendor_store.pm_team_for_unit(tx, ctx.services, unit_id)
    t, _ = await ticket_service.create(
        tx,
        ctx.services,
        type="handover",
        title=title,
        brief={"body": body, "inventory_item_id": item["id"], "quantity": quantity},
        owner_type="team",
        owner_ref=team,
        case_id=ctx.case_id,
        need_id=ctx.need["id"] if ctx.need else None,
        unit_id=unit_id,
        reservation_id=reservation_id,
        due_at=now + DELIVERY_WINDOW,
        goal_key=goal_key,
        proof_type="staff_note",
        status="open",
    )
    return int(t["id"]), False
