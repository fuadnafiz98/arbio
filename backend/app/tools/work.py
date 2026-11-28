"""Work tools: tickets for teams, vendors, property managers and outside parties.

``open_tickets`` creates one or many tickets in one transaction, under one decision
record (section 17). A job for a vendor passes the vendor checks: active, does the
trade, covers the flat's location (section 11). A choice that costs extra, such as a
weekend call-out, becomes a decision for a person (section 18).
"""

import re
from datetime import datetime, timedelta
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.db.models import reservations, scheduled_tasks, tickets, units, vendors
from app.db.session import Tx
from app.ingest.goal_keys import action_of, slugify, thing_of, trade_for, unit_goal
from app.tickets import service as ticket_service
from app.tools.registry import ToolCtx, ToolError, registry

PM_TEAM = {
    "Berlin": "property_management_de",
    "Wien": "property_management_at",
    "Vienna": "property_management_at",
}


class TicketSpec(BaseModel):
    type: Literal["job", "handover", "outside_request", "fact_check"] = "job"
    title: str
    body: str = ""
    checklist: list[str] = []
    owner_type: Literal["vendor", "team", "property_manager"] = "vendor"
    owner_ref: str | None = Field(
        None, description="Team slug or property manager id; for a vendor use vendor_id"
    )
    vendor_id: int | None = None
    worker_id: int | None = None
    vendor_reason: str | None = None
    candidates: list[dict[str, Any]] = Field(
        default_factory=list, description="The candidates that were not picked, with why"
    )
    trade: str | None = None
    skills: list[str] = []
    unit_id: str | None = None
    reservation_id: str | None = None
    goal_key: str | None = None
    planned_at: datetime | None = None
    due_at: datetime | None = None
    answer_within_minutes: int = 60
    depends_on_index: list[int] = Field(
        default_factory=list, description="Indices of tickets in this call that must finish first"
    )
    depends_on: list[int] = []
    proof_type: (
        Literal["photo", "staff_note", "reading", "device_reading", "guest_confirms", "none"] | None
    ) = None
    budget_ceiling_eur: float | None = None
    amount_eur: float | None = None
    surcharge_eur: float | None = Field(
        None, description="Extra cost when the vendor is only free at an emergency rate"
    )
    alternative_planned_at: datetime | None = Field(
        None, description="The vendor's next regular time, offered as the cheaper option"
    )
    outside_flat: bool = False
    hold_until_consent: bool = False
    consent_ticket_id: int | None = None
    owner_consent_ticket_id: int | None = None
    handle: str | None = Field(
        None, description="For a fact check: the credential handle to read on site"
    )
    need_id: int | None = None
    brief_language: str | None = None


class OpenTickets(BaseModel):
    tickets: list[TicketSpec] = Field(min_length=1)
    decision_ticket_id: int | None = None
    chosen_option: str | None = None


async def _unit_city(tx: Tx, unit_id: str | None) -> str | None:
    u = await tx.get(units, unit_id) if unit_id else None
    return u["city"] if u else None


async def _guest_free_text(tx: Tx, reservation_id: str | None, text: str) -> str:
    """A vendor's brief never carries a guest's surname (hard rule 8)."""
    if not reservation_id or not text:
        return text
    r = await tx.get(reservations, reservation_id)
    if r and r["guest_last_name"]:
        if r["guest_name"]:
            text = re.sub(
                re.escape(r["guest_name"]),
                r["guest_first_name"] or "the guest",
                text,
                flags=re.IGNORECASE,
            )
        text = re.sub(re.escape(r["guest_last_name"]), "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s{2,}", " ", text).strip()
    return text


async def _live_surcharge(
    tx: Tx,
    ctx: ToolCtx,
    *,
    vendor_id: int | None,
    trade: str | None,
    planned_at: datetime | None,
    worker_id: int | None = None,
) -> float:
    if not vendor_id:
        return 0.0
    from app.vendors.availability import free_in_window

    start = planned_at or ctx.now()
    avail = await free_in_window(
        tx,
        vendor_id,
        start,
        start + timedelta(hours=2),
        worker_id=worker_id,
        trade=trade,
        now=ctx.now(),
    )
    if avail.get("mode") == "emergency" and avail.get("callout_eur"):
        return float(avail["callout_eur"])
    return 0.0


async def _open_permission(
    ctx: ToolCtx, tx: Tx, args: OpenTickets
) -> tuple[dict[str, Any], dict[str, Any]]:
    surcharge = 0.0
    amount = 0.0
    first_unit: str | None = None
    first_vendor: int | None = None
    first_trade: str | None = None
    for spec in args.tickets:
        uid = (
            spec.unit_id
            or (ctx.case["unit_id"] if ctx.case else None)
            or (ctx.fault["scope_id"] if ctx.fault and ctx.fault["scope"] == "unit" else None)
        )
        if first_unit is None and uid:
            first_unit = uid
        if first_vendor is None and spec.vendor_id:
            first_vendor = spec.vendor_id
        trade = spec.trade or (trade_for(spec.title) if spec.owner_type == "vendor" else None)
        if first_trade is None and trade:
            first_trade = trade
        spec_surcharge = float(spec.surcharge_eur or 0)
        if spec.owner_type == "vendor" and spec.vendor_id and not args.decision_ticket_id:
            live = await _live_surcharge(
                tx,
                ctx,
                vendor_id=spec.vendor_id,
                trade=trade,
                planned_at=spec.planned_at,
                worker_id=spec.worker_id,
            )
            spec_surcharge = max(spec_surcharge, live)
        surcharge = max(surcharge, spec_surcharge)
        amount = max(amount, float(spec.amount_eur or spec.budget_ceiling_eur or 0))
    return (
        {"unit_id": first_unit, "city": await _unit_city(tx, first_unit)},
        {
            "surcharge_eur": surcharge if not args.decision_ticket_id else 0,
            "amount_eur": amount,
            "vendor_id": first_vendor,
            "trade": first_trade,
        },
    )


async def _open_decision(ctx: ToolCtx, tx: Tx, args: OpenTickets, answer: Any) -> dict[str, Any]:
    costly = [t for t in args.tickets if t.surcharge_eur]
    if not costly:
        return {}
    t = costly[0]
    vname = None
    if t.vendor_id:
        v = await tx.get(vendors, t.vendor_id)
        vname = v["name"] if v else None
    options = [
        {
            "id": "now",
            "label": f"{vname or 'Vendor'} {t.planned_at:%a %H:%M} at the emergency rate"
            if t.planned_at
            else f"{vname or 'Vendor'} now at the emergency rate",
            "cost": f"{t.surcharge_eur:.0f} EUR call-out plus hours",
            "args": {},
        }
    ]
    if t.alternative_planned_at:
        later = [s.model_dump(mode="json") for s in args.tickets]
        for s in later:
            if s.get("surcharge_eur"):
                s["planned_at"] = t.alternative_planned_at.isoformat()
                s["surcharge_eur"] = None
        options.append(
            {
                "id": "regular",
                "label": f"{vname or 'Vendor'} {t.alternative_planned_at:%a %d %b %H:%M} at the normal rate",
                "consequence": "Waits until then",
                "args": {"tickets": later},
            }
        )
    options.append({"id": "reject", "label": "Neither; handle it differently"})
    return {
        "kind": "choice",
        "title": f"{t.title}: pay the emergency rate?",
        "question": f"{vname or 'The vendor'} is free only at the emergency rate.",
        "options": options,
        "unusual": t.body[:300] if t.body else None,
    }


@registry.register(
    "open_tickets",
    OpenTickets,
    description=(
        "Open one or many tickets in one transaction: jobs for a vendor (pick one from "
        "find_vendors and give vendor_id and vendor_reason), hand-overs to a team, requests to "
        "a property manager, fact checks. A ticket whose goal is already open links instead."
    ),
    group="work",
    permission=_open_permission,
    decision=_open_decision,
)
async def open_tickets(ctx: ToolCtx, tx: Tx, args: OpenTickets) -> dict[str, Any]:
    services = ctx.services
    now = ctx.now()
    created: list[dict[str, Any]] = []
    ids: list[int] = []
    for i, spec in enumerate(args.tickets):
        unit_id = spec.unit_id or (ctx.case["unit_id"] if ctx.case else None)
        if not unit_id and ctx.fault and ctx.fault["scope"] == "unit":
            unit_id = ctx.fault["scope_id"]
        unit = await tx.get(units, unit_id) if unit_id else None
        city = unit["city"] if unit else None
        owner_type, owner_ref = spec.owner_type, spec.owner_ref
        brief_language = spec.brief_language
        if owner_type == "vendor":
            if not spec.vendor_id:
                raise ToolError(f"ticket {i}: a vendor job needs vendor_id from find_vendors")
            v = await tx.get(vendors, spec.vendor_id)
            if not v:
                raise ToolError(f"ticket {i}: unknown vendor")
            if v["status"] != "active":
                raise ToolError(
                    f"ticket {i}: vendor {v['name']} fails the vendor checks: not_active"
                )
            trade = spec.trade or trade_for(spec.title)
            if unit_id:
                from app.vendors.match import vendor_problems

                problems = await vendor_problems(tx, spec.vendor_id, trade, unit_id)
                if problems:
                    raise ToolError(
                        f"ticket {i}: vendor {v['name']} fails the vendor checks: {', '.join(problems)}"
                    )
            owner_ref = str(spec.vendor_id)
            brief_language = brief_language or (v["languages"] or ["de"])[0]
        elif owner_type == "team" and not owner_ref:
            owner_ref = PM_TEAM.get(city or "", "property_management_de")
        if not owner_ref:
            raise ToolError(f"ticket {i}: owner_ref is required")
        goal_key = spec.goal_key
        if not goal_key and unit and spec.type in ("job", "fact_check"):
            thing = thing_of(f"{spec.title} {spec.body}")
            if thing:
                goal_key = unit_goal(
                    unit["slug"],
                    thing,
                    "check" if spec.type == "fact_check" else action_of(spec.title),
                )
        depends = list(spec.depends_on) + [ids[j] for j in spec.depends_on_index if j < len(ids)]
        rsv_for_scrub = spec.reservation_id or (ctx.case["reservation_id"] if ctx.case else None)
        scrubbed_title = (
            await _guest_free_text(tx, rsv_for_scrub, spec.title)
            if owner_type == "vendor"
            else spec.title
        )
        scrubbed_checklist = (
            [await _guest_free_text(tx, rsv_for_scrub, c) for c in spec.checklist]
            if owner_type == "vendor"
            else spec.checklist
        )
        brief = {
            "body": await _guest_free_text(tx, rsv_for_scrub, spec.body or spec.title),
            "checklist": scrubbed_checklist,
        }
        if spec.handle:
            brief["handle"] = spec.handle
        if spec.hold_until_consent:
            brief["waiting_for"] = "guest consent to enter"
        status = None
        if spec.hold_until_consent:
            status = "on_hold"
        elif owner_type != "vendor":
            status = "open"
        answer_by = (
            now + timedelta(minutes=spec.answer_within_minutes)
            if owner_type == "vendor" and status is None
            else None
        )
        row, was_created = await ticket_service.create(
            tx,
            services,
            type="job" if spec.type == "fact_check" else spec.type,
            title=scrubbed_title,
            owner_type=owner_type,
            owner_ref=owner_ref,
            case_id=ctx.case_id,
            fault_id=ctx.fault_id,
            need_id=spec.need_id or (ctx.need["id"] if ctx.need else None),
            unit_id=unit_id,
            reservation_id=spec.reservation_id
            or (ctx.case["reservation_id"] if ctx.case else None),
            brief=brief,
            brief_language=brief_language,
            trade=spec.trade or (trade_for(spec.title) if owner_type == "vendor" else None),
            skills=spec.skills,
            worker_id=spec.worker_id,
            vendor_reason=spec.vendor_reason,
            candidates=spec.candidates,
            answer_by=answer_by,
            due_at=spec.due_at or spec.planned_at,
            planned_at=spec.planned_at,
            depends_on=depends,
            goal_key=goal_key,
            proof_type=("reading" if spec.type == "fact_check" else spec.proof_type)
            or ("photo" if spec.trade == "cleaning" else "staff_note"),
            budget_ceiling_eur=spec.budget_ceiling_eur,
            status=status,
        )
        ids.append(row["id"])
        created.append(
            {
                "ticket_id": row["id"],
                "title": row["title"],
                "status": row["status"],
                "owner": owner_ref,
                "created": was_created,
                "linked_to_existing": not was_created,
                "goal_key": row["goal_key"],
            }
        )
        if was_created and answer_by:
            await _schedule_wake(
                tx,
                ctx,
                answer_by,
                f"Check whether ticket {row['id']} ({row['title']}) was accepted",
                row["id"],
            )
    return {"tickets": created}


async def _schedule_wake(
    tx: Tx, ctx: ToolCtx, at: datetime, note: str, ticket_id: int | None = None
) -> None:
    await tx.insert(
        scheduled_tasks,
        {
            "name": f"wake: {note[:60]}",
            "handler": "wake_session",
            "params": {
                "session_id": ctx.session_id,
                "case_id": ctx.case_id,
                "fault_id": ctx.fault_id,
                "note": note,
                "ticket_id": ticket_id,
            },
            "schedule_kind": "once",
            "schedule_value": at.isoformat(),
            "next_run_at": at,
            "case_id": ctx.case_id,
            "fault_id": ctx.fault_id,
            "created_by": "agent",
            "max_runs": 1,
            "reason": note,
        },
    )


class AssignVendor(BaseModel):
    ticket_id: int
    vendor_id: int
    vendor_reason: str
    worker_id: int | None = None
    planned_at: datetime | None = None
    surcharge_eur: float | None = None
    consent_ticket_id: int | None = None
    answer_within_minutes: int = 60
    decision_ticket_id: int | None = None


async def _assign_permission(
    ctx: ToolCtx, tx: Tx, args: AssignVendor
) -> tuple[dict[str, Any], dict[str, Any]]:
    t = await tx.get(tickets, args.ticket_id)
    surcharge = float(args.surcharge_eur or 0)
    if not args.decision_ticket_id:
        live = await _live_surcharge(
            tx,
            ctx,
            vendor_id=args.vendor_id,
            trade=t["trade"] if t else None,
            planned_at=args.planned_at or (t["planned_at"] if t else None),
            worker_id=args.worker_id,
        )
        surcharge = max(surcharge, live)
    return (
        {
            "unit_id": t["unit_id"] if t else None,
            "city": await _unit_city(tx, t["unit_id"] if t else None),
        },
        {
            "surcharge_eur": surcharge if not args.decision_ticket_id else 0,
            "vendor_id": args.vendor_id,
            "trade": t["trade"] if t else None,
        },
    )


@registry.register(
    "assign_vendor",
    AssignVendor,
    description="Offer a job ticket to a vendor from find_vendors, or move it to the next vendor after a decline. Never back to a vendor that declined.",
    group="work",
    permission=_assign_permission,
)
async def assign_vendor(ctx: ToolCtx, tx: Tx, args: AssignVendor) -> dict[str, Any]:
    t = await tx.get(tickets, args.ticket_id)
    if not t or t["type"] != "job":
        raise ToolError("No such job ticket")
    if args.vendor_id in (t["excluded_vendor_ids"] or []):
        raise ToolError("This vendor declined the ticket; pick another")
    v = await tx.get(vendors, args.vendor_id)
    if not v:
        raise ToolError("Unknown vendor")
    if v["status"] != "active":
        raise ToolError(f"Vendor {v['name']} fails the vendor checks: not_active")
    if t["unit_id"] and t["trade"]:
        from app.vendors.match import vendor_problems

        problems = await vendor_problems(tx, args.vendor_id, t["trade"], t["unit_id"])
        if problems:
            raise ToolError(f"Vendor {v['name']} fails the vendor checks: {', '.join(problems)}")
    prev = {"owner_type": t["owner_type"], "owner_ref": t["owner_ref"], "status": t["status"]}
    row = await ticket_service.transition(
        tx,
        ctx.services,
        t,
        "offered",
        by="agent",
        owner_type="vendor",
        owner_ref=str(args.vendor_id),
        worker_id=args.worker_id,
        vendor_reason=args.vendor_reason,
        offer_count=t["offer_count"] + 1,
        answer_by=ctx.now() + timedelta(minutes=args.answer_within_minutes),
        planned_at=args.planned_at or t["planned_at"],
        brief_language=(v["languages"] or ["de"])[0],
    )
    await ticket_service.add_update(
        tx,
        t["id"],
        by="agent",
        kind="change",
        body={"assigned_to": v["name"], "reason": args.vendor_reason},
        at=ctx.now(),
    )
    await _schedule_wake(
        tx, ctx, row["answer_by"], f"Check whether {v['name']} accepted ticket {t['id']}", t["id"]
    )
    return {
        "ticket_id": t["id"],
        "status": row["status"],
        "vendor": v["name"],
        "offer_count": row["offer_count"],
        "_undo": {"ticket_id": t["id"], "restore": prev},
    }


class JointOption(BaseModel):
    id: str
    label: str
    planned_at: datetime | None = Field(
        None, description="The job's new time with this option; none keeps it"
    )
    consequence: str | None = None


class MoveJob(BaseModel):
    ticket_id: int
    planned_at: datetime | None = None
    reason: str
    minutes_moved: int | None = None
    joint_case_ids: list[int] = Field(
        default_factory=list,
        description="Other cases this move affects, such as the next guests waiting for the flat",
    )
    options: list[JointOption] = Field(
        default_factory=list, description="For a joint decision: the choices a person picks from"
    )
    decision_ticket_id: int | None = None
    chosen_option: str | None = None


async def _move_permission(
    ctx: ToolCtx, tx: Tx, args: MoveJob
) -> tuple[dict[str, Any], dict[str, Any]]:
    t = await tx.get(tickets, args.ticket_id)
    moved = (
        int(abs((args.planned_at - t["planned_at"]).total_seconds()) // 60)
        if t and t["planned_at"] and args.planned_at
        else 0
    )
    return {
        "unit_id": t["unit_id"] if t else None,
        "city": await _unit_city(tx, t["unit_id"] if t else None),
    }, {
        "minutes_moved": moved,
        "joint_case_ids": args.joint_case_ids if not args.decision_ticket_id else [],
    }


async def _move_decision(ctx: ToolCtx, tx: Tx, args: MoveJob, answer: Any) -> dict[str, Any]:
    if not args.joint_case_ids:
        return {}
    options = [
        {
            "id": o.id,
            "label": o.label,
            "consequence": o.consequence,
            "args": {
                "planned_at": o.planned_at.isoformat() if o.planned_at else None,
                "chosen_option": o.id,
            },
        }
        for o in args.options
    ] or [{"id": "approve", "label": "Move it"}, {"id": "reject", "label": "Keep it"}]
    return {
        "kind": "choice",
        "title": "Late check-out and early check-in on the same flat",
        "question": args.reason,
        "options": options,
        "joint_case_ids": args.joint_case_ids,
    }


@registry.register(
    "move_job",
    MoveJob,
    description="Move a planned job, for example a clean after a late check-out. The vendor is told.",
    group="work",
    permission=_move_permission,
    decision=_move_decision,
)
async def move_job(ctx: ToolCtx, tx: Tx, args: MoveJob) -> dict[str, Any]:
    t = await tx.get(tickets, args.ticket_id)
    if args.planned_at is None:
        if args.decision_ticket_id:
            return {
                "ticket_id": args.ticket_id,
                "moved": False,
                "chosen_option": args.chosen_option,
            }
        raise ToolError("planned_at is required")
    if not t or not ticket_service.is_open(t):
        raise ToolError("No open ticket")
    row = await ticket_service.transition(
        tx,
        ctx.services,
        t,
        t["status"],
        by="agent",
        planned_at=args.planned_at,
        due_at=args.planned_at,
    )
    await ticket_service.add_update(
        tx,
        t["id"],
        by="agent",
        kind="change",
        body={"planned_at": args.planned_at.isoformat(), "reason": args.reason},
        at=ctx.now(),
    )
    return {
        "ticket_id": t["id"],
        "planned_at": row["planned_at"].isoformat(),
        "moved": True,
        "chosen_option": args.chosen_option,
        "_undo": {
            "ticket_id": t["id"],
            "restore": {"planned_at": t["planned_at"].isoformat() if t["planned_at"] else None},
        },
    }


class HoldJob(BaseModel):
    ticket_id: int
    reason: str


@registry.register(
    "hold_job",
    HoldJob,
    description="Put a job on hold, for example a clean while the guest stays longer.",
    group="work",
)
async def hold_job(ctx: ToolCtx, tx: Tx, args: HoldJob) -> dict[str, Any]:
    t = await tx.get(tickets, args.ticket_id)
    if not t or not ticket_service.is_open(t):
        raise ToolError("No open ticket")
    await ticket_service.transition(tx, ctx.services, t, "on_hold", by="agent")
    await ticket_service.add_update(
        tx, t["id"], by="agent", kind="change", body={"on_hold": args.reason}, at=ctx.now()
    )
    return {
        "ticket_id": t["id"],
        "status": "on_hold",
        "_undo": {"ticket_id": t["id"], "restore": {"status": t["status"]}},
    }


class CancelJob(BaseModel):
    ticket_id: int
    reason: str


@registry.register(
    "cancel_job",
    CancelJob,
    description="Cancel a job that is no longer needed. The owner is told.",
    group="work",
)
async def cancel_job(ctx: ToolCtx, tx: Tx, args: CancelJob) -> dict[str, Any]:
    t = await tx.get(tickets, args.ticket_id)
    if not t or not ticket_service.is_open(t):
        raise ToolError("No open ticket")
    await ticket_service.transition(tx, ctx.services, t, "cancelled", by="agent")
    await ticket_service.add_update(
        tx, t["id"], by="agent", kind="change", body={"cancelled": args.reason}, at=ctx.now()
    )
    return {
        "ticket_id": t["id"],
        "status": "cancelled",
        "_undo": {"ticket_id": t["id"], "restore": {"status": t["status"]}},
    }


class ContactOutside(BaseModel):
    party: str = Field(description="e.g. 'building_management:HV Brandl' — never a vendor")
    text: str = Field(description="What we ask or tell them, in plain English")
    reason: str
    unit_id: str | None = None
    answer_within_minutes: int = 60


@registry.register(
    "contact_outside",
    ContactOutside,
    description="Contact a party that is not a vendor, such as building management. Creates an outside request that the engine chases.",
    group="work",
)
async def contact_outside(ctx: ToolCtx, tx: Tx, args: ContactOutside) -> dict[str, Any]:
    from app.messages.store import conversation_for, send_outbound

    now = ctx.now()
    unit_id = args.unit_id or (ctx.case["unit_id"] if ctx.case else None)
    if not unit_id and ctx.fault and ctx.fault["scope"] == "unit":
        unit_id = ctx.fault["scope_id"]
    row, created = await ticket_service.create(
        tx,
        ctx.services,
        type="outside_request",
        title=f"{args.party}: {args.reason}"[:200],
        owner_type="outside",
        owner_ref=args.party,
        case_id=ctx.case_id,
        fault_id=ctx.fault_id,
        unit_id=unit_id,
        brief={"body": args.text},
        due_at=now + timedelta(minutes=args.answer_within_minutes),
        goal_key=f"outside:{slugify(args.party)}:{ctx.fault_id or ctx.case_id}:{slugify(args.reason)[:40]}",
    )
    if created:
        conv = await conversation_for(
            tx,
            reservation_id=None,
            counterpart_type="building_management",
            counterpart_ref=args.party,
            channel="phone_or_email",
        )
        await send_outbound(
            tx,
            ctx.services,
            conversation=conv,
            text=args.text,
            sender_type="agent",
            sender_name="Arbio",
            source="engine",
            at=now,
            category="outside_request",
            recipient={"type": "outside", "ref": args.party},
            idem_key=f"outside:{row['id']}",
            case_id=ctx.case_id,
        )
        await _schedule_wake(
            tx,
            ctx,
            now + timedelta(minutes=args.answer_within_minutes),
            f"Chase {args.party} on ticket {row['id']}",
            row["id"],
        )
    return {"ticket_id": row["id"], "status": row["status"], "created": created}


class ProposeVendor(BaseModel):
    name: str
    trade: str
    city: str
    contacts: list[dict[str, str]] = []
    source_url: str | None = None
    reason: str


@registry.register(
    "propose_vendor",
    ProposeVendor,
    description="Store a vendor found outside as a candidate and ask Property Management to approve it. A candidate is never contacted before approval.",
    group="work",
)
async def propose_vendor(ctx: ToolCtx, tx: Tx, args: ProposeVendor) -> dict[str, Any]:
    from app.db.models import vendor_areas, vendor_services
    from app.tickets import decisions as decision_tickets

    v = await tx.insert(
        vendors,
        {
            "name": args.name,
            "status": "candidate",
            "contacts": args.contacts,
            "base_city": args.city,
            "notes": f"Proposed by the agent: {args.reason}. Source: {args.source_url or 'n/a'}",
            "source": "agent",
        },
    )
    await tx.insert(vendor_services, {"vendor_id": v["id"], "trade": args.trade})
    await tx.insert(vendor_areas, {"vendor_id": v["id"], "city": args.city})
    ticket = await decision_tickets.request(
        tx,
        ctx.services,
        kind="choice",
        title=f"Approve vendor candidate {args.name} ({args.trade}, {args.city})?",
        approver_type="team",
        approver_ref=PM_TEAM.get(args.city, "property_management_de"),
        question=args.reason,
        options=[{"id": "approve", "label": "Approve"}, {"id": "reject", "label": "Reject"}],
        case_ids=[ctx.case_id] if ctx.case_id else [],
        fault_id=ctx.fault_id,
        extra={"vendor_id": v["id"], "source_url": args.source_url},
    )
    return {"vendor_id": v["id"], "status": "candidate", "approval_ticket_id": ticket["id"]}
