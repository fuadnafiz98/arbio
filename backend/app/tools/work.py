"""Work tools: tickets for teams, vendors, property managers and outside parties.

``open_tickets`` creates one or many tickets in one transaction, under one decision
record. A job for a vendor passes the vendor checks: active, does the
trade, covers the flat's location. A choice that costs extra, such as a
weekend call-out, becomes a decision for a person.
"""

import re
from datetime import datetime, timedelta
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.db.models import (
    OPEN_TICKET_STATUSES,
    needs,
    reservations,
    scheduled_tasks,
    tickets,
    units,
    vendors,
)
from app.db.session import Tx
from app.ingest.goal_keys import action_of, slugify, thing_of, trade_for, unit_goal
from app.operating_lessons import routing as assignment_routing
from app.tickets import service as ticket_service
from app.tools.registry import ToolCtx, ToolError, registry

PM_TEAM = {
    "Berlin": "property_management_de",
    "Wien": "property_management_at",
    "Vienna": "property_management_at",
}


def repair_cost_ceiling(
    budget_ceiling_eur: float | None, amount_eur: float | None, surcharge_eur: float | None
) -> float:
    """The stated cap or quoted price with its additional call-out fee, whichever is higher."""
    return max(budget_ceiling_eur or 0, (amount_eur or 0) + (surcharge_eur or 0))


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
    quote_required: bool = Field(
        default=False,
        description="Request a remote written estimate only. Omit all prices and planned times.",
    )
    budget_ceiling_eur: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    amount_eur: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    surcharge_eur: float | None = Field(
        None,
        ge=0,
        allow_inf_nan=False,
        description="Extra cost when the vendor is only free at an emergency rate",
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

    @property
    def cost_ceiling(self) -> float:
        return repair_cost_ceiling(self.budget_ceiling_eur, self.amount_eur, self.surcharge_eur)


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


def _resumed_choice(ctx: ToolCtx, ticket_id: int | None, *options: str) -> bool:
    resumed = ctx.resumed_ticket
    return (
        resumed is not None
        and resumed["kind"] == "choice"
        and resumed["status"] == "decided"
        and resumed["id"] == ticket_id
        and (resumed["result"] or {}).get("option_id") in options
    )


async def with_live_callout(
    tx: Tx, ctx: ToolCtx, args: "OpenTickets | AssignVendor"
) -> "OpenTickets | AssignVendor":
    """Use the vendor's current call-out rate in the gate and in the saved decision."""
    if isinstance(args, OpenTickets):
        specs = []
        for spec in args.tickets:
            if spec.owner_type == "vendor" and spec.vendor_id and not spec.quote_required:
                fee = await _live_surcharge(
                    tx,
                    ctx,
                    vendor_id=spec.vendor_id,
                    trade=spec.trade or trade_for(spec.title),
                    planned_at=spec.planned_at,
                    worker_id=spec.worker_id,
                )
                if fee > (spec.surcharge_eur or 0):
                    spec = spec.model_copy(update={"surcharge_eur": fee})
            specs.append(spec)
        return args.model_copy(update={"tickets": specs})

    job = await tx.get(tickets, args.ticket_id)
    fee = await _live_surcharge(
        tx,
        ctx,
        vendor_id=args.vendor_id,
        trade=job["trade"] if job else None,
        planned_at=args.planned_at or (job["planned_at"] if job else None),
        worker_id=args.worker_id,
    )
    return (
        args.model_copy(update={"surcharge_eur": fee}) if fee > (args.surcharge_eur or 0) else args
    )


async def _open_permission(
    ctx: ToolCtx, tx: Tx, args: OpenTickets
) -> tuple[dict[str, Any], dict[str, Any]]:
    # The permission service needs the property of the quoted work, which can differ
    # from the case's home unit in a multi-unit repair.
    costly = max(args.tickets, key=lambda item: item.surcharge_eur or 0)
    quoted = max(args.tickets, key=lambda item: item.cost_ceiling)
    surcharge_decided = _resumed_choice(ctx, args.decision_ticket_id, "now", "regular")
    surcharge = 0 if surcharge_decided else costly.surcharge_eur or 0
    spec = costly if surcharge else quoted
    unit_id = (
        spec.unit_id
        or (ctx.case["unit_id"] if ctx.case else None)
        or (ctx.fault["scope_id"] if ctx.fault and ctx.fault["scope"] == "unit" else None)
    )
    unit = await tx.get(units, unit_id) if unit_id else None
    return (
        {
            "unit_id": unit_id,
            "city": unit["city"] if unit else None,
            "property_id": unit["property_id"] if unit else None,
        },
        {
            "surcharge_eur": surcharge,
            "amount_eur": quoted.cost_ceiling,
            "vendor_id": spec.vendor_id,
            "trade": spec.trade or (trade_for(spec.title) if spec.vendor_id else None),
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
        "a property manager, fact checks. For a repair reported by a guest without a recorded price, "
        "offer the selected vendor a remote written estimate request with quote_required=true, "
        "the trade and repair proof type. Leave prices and planned_at unset. For other quoted repairs, propose the job itself "
        "with owner_type=vendor, vendor_id, trade, budget_ceiling_eur and proof_type. "
        "The gate requests any required owner consent and resumes that exact job when approved. "
        "For an interior_lock, exterior_lock or unknown_lock need use a team handover. "
        "A handover only asks a person to take work and cannot authorize or dispatch a vendor. "
        "A ticket whose goal is already open links instead."
    ),
    group="work",
    permission=_open_permission,
    decision=_open_decision,
)
async def open_tickets(ctx: ToolCtx, tx: Tx, args: OpenTickets) -> dict[str, Any]:
    from app.routing.leak import ACTIVE_LEAK, LEAK_ASSESSMENT
    from app.tickets.proof import jobs_for_need

    services = ctx.services
    now = ctx.now()
    created: list[dict[str, Any]] = []
    ids: list[int] = []
    for i, spec in enumerate(args.tickets):
        need = await tx.get(needs, spec.need_id) if spec.need_id else ctx.need
        if (
            spec.type == "job"
            and spec.owner_type == "vendor"
            and need
            and need["case_id"] == ctx.case_id
            and need["hypothesis"] == ACTIVE_LEAK
            and any(
                job["kind"] == LEAK_ASSESSMENT and job["status"] in OPEN_TICKET_STATUSES
                for job in await jobs_for_need(tx, need)
            )
        ):
            raise ToolError("Use the existing leak assessment for this repair quote")
        if (
            need
            and need["assignment_identity"]
            and need["situation_type"] == "default_unknown"
            and spec.type != "handover"
        ):
            raise ToolError("This report needs team review before opening specialist work")
        if (
            need
            and ctx.case
            and need["case_id"] == ctx.case_id
            and (
                need["hypothesis"] in assignment_routing.LOCK_WORK
                or (need["assignment_identity"] and spec.type == "handover")
            )
        ):
            lock_work = need["hypothesis"] in assignment_routing.LOCK_WORK
            if lock_work:
                row, was_created = await assignment_routing.open_handover(
                    tx, services, ctx.case, need
                )
            else:
                row = await tx.first(
                    tx.select(
                        tickets,
                        tickets.c.need_id == need["id"],
                        tickets.c.kind == assignment_routing.WORK_REVIEW,
                        tickets.c.status != "cancelled",
                    ).order_by(tickets.c.id.desc())
                )
                if row is None:
                    raise ToolError("Intake has no assignment handover for this need")
                was_created = False
            ids.append(row["id"])
            created.append(
                {
                    "ticket_id": row["id"],
                    "title": row["title"],
                    "status": row["status"],
                    "owner": row["owner_ref"],
                    "quote_required": False,
                    "created": was_created,
                    "linked_to_existing": not was_created,
                    "goal_key": row["goal_key"],
                    "assignment": row["brief"]["assignment_route"]["initial"],
                    "type": "handover",
                    "guest_update": (
                        "The team is reviewing the lock report. No vendor estimate was requested."
                        if lock_work
                        else "The team has the report for review."
                    ),
                }
            )
            continue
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
        ceiling = spec.budget_ceiling_eur
        title = scrubbed_title
        if spec.quote_required:
            title = f"Request written {spec.trade} estimate"
            goal_key = f"quote-request:need:{ctx.need['id']}"
            ceiling = 0
            brief = {
                "body": (
                    "Provide a written estimate remotely. No call-out, entry or repair is authorized. "
                    "Reported issue: "
                    + await _guest_free_text(tx, ctx.reservation_id, ctx.need["summary"])
                ),
                "quote_required": True,
                "repair_outside_flat": spec.outside_flat,
            }
        overflow_repair = bool(
            need
            and ctx.case
            and need["case_id"] == ctx.case_id
            and need["hypothesis"] == "toilet_overflow"
            and spec.type == "job"
            and owner_type == "vendor"
            and spec.trade == "plumbing"
            and unit_id == ctx.case["unit_id"]
            and rsv_for_scrub == ctx.reservation_id
        )
        if overflow_repair:
            brief["planning"] = {"repair_before_departure_clean": True}
            if spec.quote_required:
                brief["repair_outside_flat"] = False
        if ceiling is None and spec.amount_eur is not None:
            ceiling = spec.cost_ceiling
        if (
            ceiling is None
            and spec.surcharge_eur
            and owner_type == "vendor"
            and spec.type == "job"
            and unit
        ):
            # A call-out plus hours has no quoted upper bound. The vendor must return
            # to Property Management before crossing the property's spending threshold.
            property_rules = await services.permission.property_rules(unit["property_id"])
            ceiling = max(property_rules.consent_threshold_eur, spec.surcharge_eur or 0)
        row, was_created = await ticket_service.create(
            tx,
            services,
            type="job" if spec.type == "fact_check" else spec.type,
            kind="quote_request" if spec.quote_required else None,
            title=title,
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
            proof_type=(
                "photo"
                if spec.quote_required
                else ("reading" if spec.type == "fact_check" else spec.proof_type)
                or ("photo" if spec.trade == "cleaning" else "staff_note")
            ),
            budget_ceiling_eur=ceiling,
            status=status,
        )
        ids.append(row["id"])
        created.append(
            {
                "ticket_id": row["id"],
                "title": row["title"],
                "status": row["status"],
                "owner": row["owner_ref"],
                "quote_required": bool((row["brief"] or {}).get("quote_required")),
                "created": was_created,
                "linked_to_existing": not was_created,
                "goal_key": row["goal_key"],
            }
        )
        if was_created and overflow_repair:
            from app.planning.service import request_replan

            await request_replan(
                tx, services, [unit_id], "repair_reported", key=f"repair-before-clean:{row['id']}"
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
    owner_consent_ticket_id: int | None = None


async def _assign_permission(
    ctx: ToolCtx, tx: Tx, args: AssignVendor
) -> tuple[dict[str, Any], dict[str, Any]]:
    t = await tx.get(tickets, args.ticket_id)
    surcharge_decided = _resumed_choice(ctx, args.decision_ticket_id, "approve")
    return (
        {
            "unit_id": t["unit_id"] if t else None,
            "city": await _unit_city(tx, t["unit_id"] if t else None),
        },
        {
            "surcharge_eur": 0 if surcharge_decided else args.surcharge_eur or 0,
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
    from app.db.models import planning_work
    from app.planning.service import lock_calendar

    await lock_calendar(tx)
    t = await tx.get(tickets, args.ticket_id)
    if not t or t["type"] != "job":
        raise ToolError("No such job ticket")
    if await tx.get(planning_work, t["id"]):
        raise ToolError("Operations plans the person and time for this job")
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
    from app.db.models import planning_work
    from app.planning.service import PlanningError, lock_calendar, move_turnover
    from app.timeutil import to_local, tz_for_unit

    await lock_calendar(tx)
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
    if work := await tx.get(planning_work, t["id"]):
        if (
            not args.chosen_option
            or not args.joint_case_ids
            or not _resumed_choice(ctx, args.decision_ticket_id, args.chosen_option)
            or work["departure_reservation_id"] != ctx.reservation_id
            or args.planned_at.utcoffset() is None
        ):
            raise ToolError("Operations plans the person and time for this job")
        departure = await tx.get(reservations, work["departure_reservation_id"])
        if not departure:
            raise ToolError("The departure booking is no longer available")
        timezone = await tz_for_unit(tx, work["unit_id"])
        checkout_time = to_local(args.planned_at, timezone).time().isoformat(timespec="minutes")
        try:
            row = await move_turnover(
                tx,
                ctx.services,
                t,
                work,
                args.planned_at,
                checkout_time,
                by="agent",
                reason=args.reason,
            )
        except PlanningError as exc:
            raise ToolError(str(exc)) from exc
        return {
            "ticket_id": t["id"],
            "planned_at": row["planned_at"].isoformat(),
            "moved": True,
            "chosen_option": args.chosen_option,
            "_undo": {
                "ticket_id": t["id"],
                "planning_turnover": {
                    "reservation_id": departure["resource_id"],
                    "planned_at": t["planned_at"].isoformat(),
                    "check_out_time": departure["check_out_time"],
                    "moved_to": row["planned_at"].isoformat(),
                    "revised_checkout_time": checkout_time,
                },
            },
        }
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
