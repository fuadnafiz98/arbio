"""Resource tools: holds on unit-nights, access windows, automatic messages."""

from datetime import date, datetime, time
from typing import Any
from zoneinfo import ZoneInfo

from pydantic import BaseModel

from app.db.models import access_codes, conversations, locks, messages, reservations, units
from app.db.session import Tx
from app.gate.coordinator import HoldConflict, place_hold, release
from app.ingest.redact import make_handle
from app.tools.registry import ToolCtx, ToolError, registry

BERLIN = ZoneInfo("Europe/Berlin")


class HoldUnit(BaseModel):
    unit_id: str
    nights_from: date
    nights_to: date
    reservation_id: str | None = None
    reason: str


@registry.register(
    "hold_unit",
    HoldUnit,
    description="Hold a flat for nights [from, to) before offering it to anyone. Another case's hold on the same nights becomes one joint decision.",
    group="resources",
    claims_nights=True,
)
async def hold_unit(ctx: ToolCtx, tx: Tx, args: HoldUnit) -> dict[str, Any]:
    from app.stays.availability import is_free

    if args.nights_to <= args.nights_from:
        raise ToolError("nights_to must be after nights_from")
    if not await is_free(
        tx,
        args.unit_id,
        args.nights_from,
        args.nights_to,
        ignore_reservation_ids=[args.reservation_id] if args.reservation_id else [],
    ):
        raise ToolError("The flat is not free for every one of those nights")
    try:
        hold = await place_hold(
            tx,
            unit_id=args.unit_id,
            start=args.nights_from,
            end=args.nights_to,
            case_id=ctx.case_id,
            reservation_id=args.reservation_id,
            reason=args.reason,
        )
    except HoldConflict as exc:
        from app.tickets import decisions as decision_tickets

        other = exc.other
        case_ids = [c for c in (ctx.case_id, other["for_case"] if other else None) if c]
        ticket = await decision_tickets.request(
            tx,
            ctx.services,
            kind="choice",
            title=f"Two cases want the same nights in {args.unit_id}",
            approver_type="team",
            approver_ref="central_ops",
            question="Which stay gets the flat?",
            options=[{"id": f"case_{c}", "label": f"Case {c}"} for c in case_ids],
            case_ids=case_ids,
            fault_id=ctx.fault_id,
        )
        raise ToolError(
            f"Those nights are held by another case; joint decision {ticket['id']} opened"
        ) from exc
    return {
        "hold_id": hold["id"],
        "unit_id": args.unit_id,
        "nights": [args.nights_from.isoformat(), args.nights_to.isoformat()],
    }


class ReleaseHold(BaseModel):
    hold_id: int
    reason: str


@registry.register(
    "release_hold",
    ReleaseHold,
    description="Release a hold that is no longer needed.",
    group="resources",
)
async def release_hold(ctx: ToolCtx, tx: Tx, args: ReleaseHold) -> dict[str, Any]:
    row = await release(tx, ctx.services, args.hold_id, reason=args.reason)
    if not row:
        raise ToolError("No such hold")
    return {"hold_id": args.hold_id, "status": "released"}


class AccessWindow(BaseModel):
    reservation_id: str
    unit_id: str
    valid_from: datetime | None = None
    valid_to: datetime | None = None


@registry.register(
    "set_access_window",
    AccessWindow,
    description="Give the guest's personal code access to a flat's locks for a window (mock lock adapter).",
    group="resources",
)
async def set_access_window(ctx: ToolCtx, tx: Tx, args: AccessWindow) -> dict[str, Any]:
    rsv = await tx.get(reservations, args.reservation_id)
    unit = await tx.get(units, args.unit_id)
    if not rsv or not unit:
        raise ToolError("Unknown stay or flat")
    start = args.valid_from or datetime.combine(
        rsv["arrival_date"], time.fromisoformat(rsv["check_in_time"] or "15:00"), BERLIN
    )
    end = args.valid_to or datetime.combine(
        rsv["departure_date"], time.fromisoformat(rsv["check_out_time"] or "11:00"), BERLIN
    )
    scope = [s for s in (unit["resource_id"], unit["building_id"], unit["property_id"]) if s]
    rows = await tx.all(tx.select(locks, locks.c.scope_id.in_(scope)))
    added = []
    for lock in rows:
        rid = f"slc-eng-{args.reservation_id[-8:]}-{lock['resource_id'][-6:]}"
        if await tx.get(access_codes, rid):
            continue
        await tx.insert(
            access_codes,
            {
                "resource_id": rid,
                "lock_id": lock["resource_id"],
                "reservation_id": args.reservation_id,
                "handle": make_handle(args.reservation_id, "door_code"),
                "valid_from": start,
                "valid_until": end,
                "status": "scheduled",
            },
        )
        added.append(rid)
    return {"access_codes": added, "_undo": {"delete_access_codes": added}}


class HoldAutoMessage(BaseModel):
    reservation_id: str
    category: str = "checkin_guide"
    reason: str


@registry.register(
    "hold_automatic_message",
    HoldAutoMessage,
    description="Hold a scheduled automatic message (such as the check-in guide) that must not go out as planned.",
    group="resources",
)
async def hold_automatic_message(ctx: ToolCtx, tx: Tx, args: HoldAutoMessage) -> dict[str, Any]:
    convs = await tx.all(
        tx.select(conversations, conversations.c.reservation_id == args.reservation_id)
    )
    held = []
    for c in convs:
        for m in await tx.all(
            tx.select(
                messages,
                messages.c.conversation_id == c["id"],
                messages.c.category == args.category,
                messages.c.scheduled_for.isnot(None),
                messages.c.delivery_status == "scheduled",
            )
        ):
            await tx.set(messages, m["id"], held=True, delivery_status="held")
            held.append(m["id"])
    if not held:
        raise ToolError("No scheduled message of that kind to hold")
    return {"held_message_ids": held, "_undo": {"unhold_message_ids": held}}
