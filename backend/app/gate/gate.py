"""The gate.

Checks run in this order and the first failure decides: hard rules, fact status,
audience, consent, then the permission port's answer. ``allow`` runs and is logged;
``notify`` runs and a person can undo it inside the window; ``ask`` becomes a decision
ticket and the call waits; ``deny`` is refused with the reason.

Each changing call is idempotent: its key is the event id, the tool and a hash of the
arguments. A repeated call returns the first result. The tool's own rows and the tool
result in the session are written in one short transaction.

Design note: every change, whether a rule, the model or a voice call asked for it, passes
this one place, so the checks are enforced in code and do not depend on what a prompt
says. The gate is only as strict as the checks listed above; it does not judge whether
an allowed action was a good idea.
"""

import logging
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from pydantic import BaseModel

from app.agent import session as sessions
from app.db.models import (
    assist_items,
    cases,
    decisions,
    facts,
    holds,
    outbound_calls,
    properties,
    reservations,
    ticket_updates,
    units,
    vendor_time_off,
)
from app.db.session import Tx
from app.events.stream import Audience
from app.gate import hard_rules
from app.gate.coordinator import HoldConflict
from app.ports.permission import PermissionAnswer, PermissionUnavailable
from app.tickets import decisions as decision_tickets
from app.tools.registry import Tool, ToolCtx, ToolError

log = logging.getLogger(__name__)


@dataclass
class Verdict:
    status: str  # done | pending_approval | refused
    result: dict[str, Any] = field(default_factory=dict)
    reason: str | None = None
    level: str | None = None
    decision_id: int | None = None
    ticket_id: int | None = None

    def as_tool_result(self) -> dict[str, Any]:
        out: dict[str, Any] = dict(self.result)
        if "status" in out:
            out["result_status"] = out.pop("status")  # the gate's status always wins
        out["status"] = self.status
        if self.reason:
            out["reason"] = self.reason
        if self.ticket_id:
            out["decision_ticket_id"] = self.ticket_id
        if self.level:
            out["level"] = self.level
        return out


async def base_resource(
    ctx: ToolCtx, tx: Tx, args: BaseModel
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Resource and context every permission check gets."""
    a = args.model_dump(mode="json")
    rsv_id = a.get("reservation_id") or (ctx.case["reservation_id"] if ctx.case else None)
    unit_id = a.get("unit_id") or (ctx.case["unit_id"] if ctx.case else None)
    if not unit_id and ctx.fault and ctx.fault["scope"] == "unit":
        unit_id = ctx.fault["scope_id"]
    rsv = await tx.get(reservations, rsv_id) if rsv_id else None
    unit = await tx.get(units, unit_id) if unit_id else None
    prop_id = unit["property_id"] if unit else None
    city = unit["city"] if unit else None
    if not prop_id and ctx.fault:
        if ctx.fault["scope"] == "property":
            prop_id = ctx.fault["scope_id"]
        elif ctx.fault["scope"] == "building":
            bld = await tx.get(properties, ctx.fault["scope_id"])
            if bld:
                parent = await tx.first(
                    tx.select(properties, properties.c.pms_id == bld["parent_pms_id"])
                )
                prop_id = parent["resource_id"] if parent else None
                city = bld["city"]
    resource = {
        "case_id": ctx.case_id,
        "fault_id": ctx.fault_id,
        "reservation_id": rsv_id,
        "unit_id": unit_id,
        "property_id": prop_id,
        "city": city,
    }
    guest_in_flat = False
    if unit_id:
        guest_in_flat = await hard_rules.stay_live_at(tx, unit_id, ctx.now()) is not None
    context = {
        "situation_type": ctx.situation_type,
        "guest_in_flat": guest_in_flat,
        "at": ctx.now().isoformat(),
        "payment_state": rsv["payment_state"] if rsv else None,
        "identity_verified": rsv["identity_verified"] if rsv else None,
        "decision_ticket_id": a.get("decision_ticket_id"),
        "kind": a.get("kind"),
    }
    return resource, context


async def _record(
    tx: Tx,
    ctx: ToolCtx,
    tool: str,
    args: dict[str, Any],
    *,
    verdict: str,
    level: str | None,
    answer: PermissionAnswer | None,
    result: dict[str, Any] | None,
    undo: dict[str, Any] | None = None,
) -> int:
    now = ctx.now()
    undo_until = None
    if level == "notify" and answer and answer.undo_window_seconds:
        undo_until = now + timedelta(seconds=answer.undo_window_seconds)
    actor = ctx.actor.get("sub") or "agent"
    row = await tx.insert(
        decisions,
        {
            "session_id": ctx.session_id,
            "seq": ctx.session["last_seq"],
            "event_id": ctx.event["id"] if ctx.event else None,
            "case_id": ctx.case_id,
            "fault_id": ctx.fault_id,
            "need_id": ctx.need["id"] if ctx.need else None,
            "actor": actor,
            "tool": tool,
            "args": args,
            "decided": f"{tool}: {verdict}",
            "lane": ctx.lane,
            "rule_ids": list(ctx.rule_ids or []),
            "snapshot": ctx.snapshot,
            "snapshot_hash": ctx.snapshot_hash,
            "verdict": verdict,
            "level": level,
            "policy_version": answer.policy_version if answer else None,
            "permission": answer.model_dump() if answer else None,
            "context_items": ctx.context_items,
            "result": result,
            "undo": undo,
            "undo_until": undo_until,
            "situation_type": ctx.situation_type,
            "at": now,
        },
    )
    ctx.services.analytics.log(
        "decision_log",
        {
            "session_id": ctx.session_id,
            "at": now,
            "decision_id": row["id"],
            "case_id": ctx.case_id or 0,
            "tool": tool,
            "lane": ctx.lane or "",
            "rule_ids": [int(r) for r in (ctx.rule_ids or [])],
            "level": level or "",
            "verdict": verdict,
            "decided": f"{tool}: {verdict}",
            "policy_version": answer.policy_version if answer else "",
            "actor": actor,
        },
    )
    ctx.services.bus.publish(
        "decision.recorded", row["id"], f"{tool}: {verdict}", now, Audience(), case_id=ctx.case_id
    )
    return int(row["id"])


async def _append_result(tx: Tx, ctx: ToolCtx, tool: str, idem: str, verdict: Verdict) -> None:
    await sessions.append(
        ctx.services,
        ctx.session_id,
        "tool_result",
        tool=tool,
        idem_key=idem,
        verdict=verdict.status,
        raw=verdict.as_tool_result(),
        text=_short(verdict),
        event_id=ctx.event["id"] if ctx.event else None,
        decision_id=verdict.decision_id,
        tx=tx,
    )


def _short(v: Verdict) -> str:
    if v.status == "refused":
        return f"refused: {v.reason}"
    if v.status == "pending_approval":
        return f"waiting for decision {v.ticket_id}"
    return "done"


async def run_read(ctx: ToolCtx, tool: Tool, args: BaseModel) -> dict[str, Any]:
    async with ctx.services.db.tx() as tx:
        try:
            result = await tool.run(ctx, tx, args)
        except ToolError as exc:
            result = {"status": "error", "error": str(exc)}
    await sessions.append(
        ctx.services,
        ctx.session_id,
        "tool_result",
        tool=tool.name,
        verdict="read",
        raw=_trim(result),
        text=f"{tool.name} read",
        event_id=ctx.event["id"] if ctx.event else None,
    )
    return result


def _trim(result: dict[str, Any], limit: int = 20000) -> dict[str, Any]:
    import json

    body = json.dumps(result, default=str)
    if len(body) <= limit:
        return json.loads(body)
    return {"truncated": True, "preview": body[:limit]}


async def submit(ctx: ToolCtx, tool: Tool, args: BaseModel, *, idem: str | None = None) -> Verdict:
    """Run one changing call through the checks. Never raises for a refusal."""
    services = ctx.services
    idem = idem or ctx.idem_key(tool.name, args)
    a = args.model_dump(mode="json")
    async with services.db.tx() as tx:
        stored = await sessions.find_idem(tx, ctx.session_id, idem)
        # A staged reply lived only in the turn that staged it: a retried turn (one that
        # yielded to the guest) runs the call again so the reply is staged anew. Sending
        # stays once-only: the turn's single flush uses turn_reply:s{session}:e{event}.
        staged = bool(stored) and (stored["raw"] or {}).get("result_status") == "staged"
        if stored and stored["verdict"] in ("done", "pending_approval") and not staged:
            raw = dict(stored["raw"] or {})
            status = raw.pop("status", stored["verdict"])
            if "result_status" in raw:
                raw["status"] = raw.pop("result_status")
            return Verdict(status=status, result=raw, decision_id=stored["decision_id"])

    async with services.db.tx() as tx:
        # 0. A case in person mode: the agent sends nothing to the guest.
        if ctx.mode == "assist" and tool.name in (
            "message_guest",
            "ask_clarifying_question",
            "send_credential",
        ):
            v = Verdict(
                "refused", reason="A person is in charge of this conversation; suggest instead"
            )
            v.decision_id = await _record(
                tx, ctx, tool.name, a, verdict="refused", level=None, answer=None, result=None
            )
            await _append_result(tx, ctx, tool.name, idem, v)
            return v

        if tool.name in ("open_tickets", "assign_vendor"):
            from app.tools.work import with_live_callout

            args = await with_live_callout(tx, ctx, args)
            a = args.model_dump(mode="json")

        # 1. Hard rules.
        try:
            rule = await hard_rules.check(ctx, tx, tool.name, args)
        except PermissionUnavailable:
            if ctx.case:
                await tx.set(
                    cases,
                    ctx.case["id"],
                    flags=list({*(ctx.case["flags"] or []), "permission_unavailable"}),
                )
            v = Verdict(
                "refused", reason="The permission service is unreachable; no changing tool runs"
            )
            v.decision_id = await _record(
                tx, ctx, tool.name, a, verdict="refused", level=None, answer=None, result=None
            )
            await _append_result(tx, ctx, tool.name, idem, v)
            return v
        if rule.refuse:
            v = Verdict("refused", reason=f"Hard rule {rule.rule}: {rule.refuse}")
            v.decision_id = await _record(
                tx,
                ctx,
                tool.name,
                a,
                verdict="refused",
                level=None,
                answer=None,
                result={"rule": rule.rule},
            )
            await _append_result(tx, ctx, tool.name, idem, v)
            return v

        # 2. Fact status: a brief may not present a fact with a better status than it has.
        problem = await _fact_status_problem(tx, a)
        if problem:
            v = Verdict("refused", reason=problem)
            v.decision_id = await _record(
                tx, ctx, tool.name, a, verdict="refused", level=None, answer=None, result=None
            )
            await _append_result(tx, ctx, tool.name, idem, v)
            return v

        # 3-5. Audience and consent are part of the tool and hard rules; now the permission port.
        resource, context = await base_resource(ctx, tx, args)
        if tool.permission:
            extra_r, extra_c = await tool.permission(ctx, tx, args)
            resource.update(extra_r)
            context.update(extra_c)
        actor = ctx.actor or {"type": "agent", "session_id": ctx.session_id}
        try:
            answer = await services.permission.check(actor, f"tool:{tool.name}", resource, context)
        except PermissionUnavailable:
            if ctx.case:
                await tx.set(
                    cases,
                    ctx.case["id"],
                    flags=list({*(ctx.case["flags"] or []), "permission_unavailable"}),
                )
            v = Verdict(
                "refused", reason="The permission service is unreachable; no changing tool runs"
            )
            v.decision_id = await _record(
                tx, ctx, tool.name, a, verdict="refused", level=None, answer=None, result=None
            )
            await _append_result(tx, ctx, tool.name, idem, v)
            return v

        level = answer.decision
        resumed = ctx.resumed_ticket
        if level == "deny":
            v = Verdict("refused", reason=answer.reason or "Denied by policy", level="deny")
            v.decision_id = await _record(
                tx, ctx, tool.name, a, verdict="refused", level="deny", answer=answer, result=None
            )
            await _append_result(tx, ctx, tool.name, idem, v)
            return v

        if rule.force_ask:
            level = "ask"
        elif (
            level == "ask"
            and answer.approver
            and answer.approver.type == "property_manager"
            and answer.approver.ref in rule.approved_owners
        ):
            level = "allow"
        elif (
            resumed is not None
            and resumed["status"] == "decided"
            and resumed["kind"] != "owner_consent"
        ):
            level = "allow" if level == "ask" else level
        elif ctx.force_ask and level in ("allow", "notify") and tool.name not in _ALWAYS_ALLOWED:
            # A trial playbook or an unknown problem: every step above allow asks.
            if level == "notify":
                level = "ask"

        if level == "ask":
            try:
                spec = await _decision_spec(ctx, tx, tool, args, answer, rule)
            except ToolError as exc:
                v = Verdict("refused", reason=str(exc), level="ask")
                v.decision_id = await _record(
                    tx,
                    ctx,
                    tool.name,
                    a,
                    verdict="refused",
                    level="ask",
                    answer=answer,
                    result=None,
                )
                await _append_result(tx, ctx, tool.name, idem, v)
                return v
            joint = [c for c in spec.pop("joint_case_ids", []) if c and c != ctx.case_id]
            pending_args = dict(a)
            alloc_id = (spec.get("extra") or {}).get("allocation_id")
            if alloc_id is not None:
                pending_args["allocation_id"] = alloc_id
            decision_id = await _record(
                tx,
                ctx,
                tool.name,
                pending_args,
                verdict="pending_approval",
                level="ask",
                answer=answer,
                result=None,
            )
            ticket = await decision_tickets.request(
                tx,
                services,
                **spec,
                case_ids=([ctx.case_id] if ctx.case_id else []) + joint,
                fault_id=ctx.fault_id,
                need_id=ctx.need["id"] if ctx.need else None,
                on_shift=[s.model_dump() for s in answer.on_shift],
                next_available_at=answer.next_available_at,
                waiting=[
                    {
                        "session_id": ctx.session_id,
                        "tool": tool.name,
                        "args": pending_args,
                        "idem_key": idem,
                        "decision_id": decision_id,
                    }
                ],
            )
            if alloc_id is not None:
                from app.db.models import scheduled_tasks
                from app.inventory import service as inv_service

                await inv_service.link_decision_ticket(tx, int(alloc_id), int(ticket["id"]))
                if ticket["decide_by"]:
                    await tx.insert(
                        scheduled_tasks,
                        {
                            "name": f"wake: inventory approval {ticket['id']}",
                            "handler": "wake_session",
                            "params": {
                                "session_id": ctx.session_id,
                                "case_id": ctx.case_id,
                                "note": f"Check owner approval for extra inventory (ticket {ticket['id']})",
                                "decision_ticket_id": ticket["id"],
                                "kind": "inventory_approval_timeout",
                            },
                            "schedule_kind": "once",
                            "schedule_value": ticket["decide_by"].isoformat(),
                            "next_run_at": ticket["decide_by"],
                            "case_id": ctx.case_id,
                            "created_by": "agent",
                            "max_runs": 1,
                            "reason": "inventory owner approval deadline",
                        },
                    )
            for cid in joint:
                # One decision, several cases: each waiting session wakes when it is made.
                other = await sessions.ensure(tx, "case", cid)
                await decision_tickets.add_waiting(
                    tx, services, ticket["id"], other["id"], tool="wait", args={}, idem_key=None
                )
            v_result: dict[str, Any] = {
                "approver": spec["approver_ref"],
                "decide_by": ticket["decide_by"].isoformat() if ticket["decide_by"] else None,
                "on_shift": [s.name for s in answer.on_shift],
                "next_available_at": answer.next_available_at,
            }
            if alloc_id is not None:
                v_result["allocation_id"] = alloc_id
            v = Verdict(
                "pending_approval",
                result=v_result,
                level="ask",
                decision_id=decision_id,
                ticket_id=ticket["id"],
            )
            await _append_result(tx, ctx, tool.name, idem, v)
            return v

        # Person mode: allow-level back-office tools run; notify-level tools wait
        # as proposed-action cards for the person to run with one click.
        if (
            ctx.mode == "assist"
            and level == "notify"
            and ctx.case_id is not None
            and (ctx.actor or {}).get("type", "agent") == "agent"
        ):
            item = await tx.insert(
                assist_items,
                {
                    "case_id": ctx.case_id,
                    "kind": "proposed_action",
                    "body": {
                        "key": f"proposed:{tool.name}:{idem}",
                        "tool": tool.name,
                        "args": a,
                        "level": "notify",
                        "reason": answer.reason or f"Proposed {tool.name.replace('_', ' ')}",
                        "idem_key": idem,
                    },
                    "source_refs": [],
                    "event_id": ctx.event["id"] if ctx.event else None,
                    "created_at": ctx.now(),
                },
            )
            v = Verdict(
                "pending_approval",
                result={
                    "proposed_action_id": item["id"],
                    "tool": tool.name,
                    "reason": "Waiting on assist panel in person mode",
                },
                level="notify",
            )
            v.decision_id = await _record(
                tx,
                ctx,
                tool.name,
                a,
                verdict="proposed_action",
                level="notify",
                answer=answer,
                result=v.result,
            )
            await _append_result(tx, ctx, tool.name, idem, v)
            tx.after_commit(
                lambda: services.bus.publish(
                    "assist.updated",
                    ctx.case_id,
                    f"proposed action: {tool.name}",
                    ctx.now(),
                    Audience(),
                    case_id=ctx.case_id,
                )
            )
            return v

        # allow / notify: run it.
        before_outbound = await tx.scalars(
            tx.select_cols(outbound_calls, outbound_calls.c.id).where(
                outbound_calls.c.status == "pending"
            )
        )
        try:
            async with tx.conn.begin_nested():
                result = await tool.run(ctx, tx, args)
        except HoldConflict as exc:
            from app.agent import session as session_store

            other = exc.other
            other_case = other["for_case"] if other else None
            case_ids = list(dict.fromkeys(c for c in (ctx.case_id, other_case) if c))
            unit_ref = a.get("unit_id") or (other["unit_id"] if other else "unknown")
            ticket = await decision_tickets.request(
                tx,
                services,
                kind="choice",
                title=f"Two cases want the same nights in {unit_ref}",
                approver_type="team",
                approver_ref="central_ops",
                question="Which stay gets the flat?",
                options=[{"id": f"case_{c}", "label": f"Case {c}"} for c in case_ids],
                case_ids=case_ids,
                fault_id=ctx.fault_id,
                unit_id=unit_ref,
                waiting=[
                    {
                        "session_id": ctx.session_id,
                        "tool": tool.name,
                        "args": a,
                        "idem_key": idem,
                        "decision_id": None,
                    }
                ],
            )
            if other_case and other_case != ctx.case_id:
                other_session = await session_store.for_subject(tx, "case", int(other_case))
                if other_session:
                    await decision_tickets.add_waiting(
                        tx,
                        services,
                        ticket["id"],
                        session_id=other_session["id"],
                        tool="wait",
                        args={"unit_id": unit_ref},
                        idem_key=f"joint:{ticket['id']}:s{other_session['id']}",
                    )
            v = Verdict(
                "pending_approval",
                reason="Those nights are held by another case; joint decision opened",
                ticket_id=ticket["id"],
                level="ask",
            )
            v.decision_id = await _record(
                tx,
                ctx,
                tool.name,
                a,
                verdict="pending_approval",
                level="ask",
                answer=answer,
                result={"decision_ticket_id": ticket["id"], "joint_case_ids": case_ids},
            )
            await _append_result(tx, ctx, tool.name, idem, v)
            return v
        except ToolError as exc:
            v = Verdict("refused", reason=str(exc), level=level)
            v.decision_id = await _record(
                tx, ctx, tool.name, a, verdict="refused", level=level, answer=answer, result=None
            )
            await _append_result(tx, ctx, tool.name, idem, v)
            return v
        undo = result.pop("_undo", None) if isinstance(result, dict) else None
        v = Verdict("done", result=result, level=level)
        v.decision_id = await _record(
            tx,
            ctx,
            tool.name,
            a,
            verdict="done",
            level=level,
            answer=answer,
            result=result,
            undo=undo,
        )
        # Delivery caused by a notify-level action waits until its undo window passes.
        if level == "notify" and answer and answer.undo_window_seconds:
            deliver_after = ctx.now() + timedelta(seconds=answer.undo_window_seconds)
            existing_set = set(before_outbound)
            new_calls = await tx.all(
                tx.select(outbound_calls, outbound_calls.c.status == "pending")
            )
            for oc in new_calls:
                if oc["id"] not in existing_set:
                    await tx.set(
                        outbound_calls,
                        oc["id"],
                        deliver_after=deliver_after,
                        decision_id=v.decision_id,
                    )
        await _append_result(tx, ctx, tool.name, idem, v)
        if level == "notify":
            services.bus.publish(
                "decision.recorded",
                v.decision_id,
                f"{tool.name} done; can be undone",
                ctx.now(),
                Audience(),
                notify=True,
            )
        return v


# Tools that never ask, even in the open lane (they only read, propose, or ask).
_ALWAYS_ALLOWED = {
    "message_guest",
    "ask_clarifying_question",
    "make_promise",
    "propose_rule",
    "propose_playbook_change",
    "playbook_does_not_fit",
    "finish_turn",
    "propose_knowledge_fix",
    "mark_fact_disputed",
    "request_money_decision",
    "schedule_task",
    "reschedule_next_run",
    "cancel_task",
    "hold_unit",
    "release_hold",
}


async def check_resume_freshness(
    tx: Tx,
    services: Any,
    tool_name: str,
    args: dict[str, Any],
    ticket: Any,
) -> str | None:
    """Re-check whether a resumed decision is still valid before running.

    Returns a human-readable stale reason if something changed while waiting, else ``None``.
    """
    from datetime import datetime

    now = services.now()

    # 1. Hold freshness: if the call relies on a hold, it must still be active and not taken by a booking.
    hold_id = args.get("hold_id")
    if hold_id:
        h = await tx.get(holds, int(hold_id))
        if h is None or h["status"] != "active":
            status = h["status"] if h else "missing"
            return f"the hold expired or is no longer active ({status})"
        if args.get("to_unit_id") and h["unit_id"] != args["to_unit_id"]:
            return "the hold does not match the target flat"
        rng = h["nights"]
        if rng and rng.lower and rng.upper:
            from app.stays.availability import is_free

            rsv_skip = [args["reservation_id"]] if args.get("reservation_id") else []
            if not await is_free(
                tx,
                h["unit_id"],
                rng.lower,
                rng.upper,
                ignore_reservation_ids=rsv_skip,
                ignore_hold_ids=[h["id"]],
            ):
                return "another booking took the held nights"

    # 2. Stay freshness: guest hasn't checked out or cancelled before a move/cancel/entry/inventory.
    rid = args.get("reservation_id") or ticket["reservation_id"]
    if rid and tool_name in (
        "move_reservation",
        "cancel_reservation",
        "open_tickets",
        "assign_vendor",
        "request_extra_inventory",
    ):
        rsv = await tx.get(reservations, rid)
        if rsv and rsv["lifecycle_state"] in ("post_checkout", "completed", "cancelled"):
            return f"the guest stay is already {rsv['lifecycle_state']}"

    # 2b. Inventory hold and stock freshness.
    if tool_name == "request_extra_inventory":
        from app.db.models import inventory_allocations, inventory_items
        from app.inventory import service as inv_service

        item_id = args.get("item_id") or (ticket["decision"] or {}).get("inventory_item_id")
        item = await tx.get(inventory_items, int(item_id)) if item_id else None
        if item is None:
            return "the requested inventory item no longer exists"
        if item["status"] != "available":
            return f"the requested {item['name']} is no longer available ({item['status'].replace('_', ' ')})"
        alloc_id = args.get("allocation_id") or (ticket["decision"] or {}).get("allocation_id")
        if alloc_id:
            alloc = await tx.get(inventory_allocations, int(alloc_id))
            if alloc is None or alloc["status"] != "held":
                status = alloc["status"] if alloc else "missing"
                return f"the inventory hold expired or is no longer held ({status})"
        else:
            qty = int(args.get("quantity") or 1)
            avail = await inv_service.effective_available(tx, item)
            if avail < qty:
                return f"not enough stock left for {item['name']} (available {avail})"

    # 3. Vendor slot freshness: planned_at has not passed and vendor is not on time off.
    slot_checks: list[tuple[Any, Any]] = [(args.get("planned_at"), args.get("vendor_id"))]
    if tool_name == "open_tickets" and isinstance(args.get("tickets"), list):
        for spec in args["tickets"]:
            if isinstance(spec, dict):
                slot_checks.append((spec.get("planned_at"), spec.get("vendor_id")))
    for planned_raw, vid in slot_checks:
        if not planned_raw:
            continue
        try:
            planned = (
                planned_raw
                if isinstance(planned_raw, datetime)
                else datetime.fromisoformat(str(planned_raw))
            )
            if planned < now:
                return "the offered vendor slot has already passed"
            if vid:
                offs = await tx.all(
                    tx.select(vendor_time_off, vendor_time_off.c.vendor_id == int(vid))
                )
                for off in offs:
                    per = off["period"]
                    if per and per.lower and per.upper and per.lower <= planned <= per.upper:
                        return "the vendor is now on time off during the planned slot"
        except (TypeError, ValueError):
            pass

    # 4. Repeat decider authorization check when resuming a staff/admin decision.
    decided_by = ticket["decided_by"] if "decided_by" in ticket else None
    if decided_by and ticket["owner_type"] == "team":
        audit = await tx.first(
            tx.select(
                ticket_updates,
                ticket_updates.c.ticket_id == ticket["id"],
                ticket_updates.c.kind == "change",
                ticket_updates.c.by == decided_by,
                ticket_updates.c.body.has_key("decider"),
            ).order_by(ticket_updates.c.id.desc())
        )
        # Older decisions have no identity snapshot. The original authorization still applies.
        if audit:
            decider = audit["body"]["decider"]
            terms = ticket["decision"] or {}
            try:
                check_res = await services.permission.check_decider(
                    decider,
                    f"ticket:decide:{ticket['kind']}",
                    {
                        "ticket_id": ticket["id"],
                        "kind": ticket["kind"],
                        "approver_ref": ticket["owner_ref"],
                        "reservation_id": ticket["reservation_id"] or terms.get("reservation_id"),
                        "property_id": (terms.get("property_ids") or [None])[0],
                        "amount_eur": terms.get("amount_eur"),
                    },
                    ticket["result"] or {},
                    step_up=decider["step_up"],
                )
                if not check_res.valid:
                    return f"decider no longer authorized ({check_res.reason or 'denied'})"
            except PermissionUnavailable:
                return "permission service unavailable during resume check"

    # 5. Fact status freshness: a brief or fact referenced must not have turned conflicting.
    problem = await _fact_status_problem(tx, args)
    if problem:
        return problem

    return None


async def _fact_status_problem(tx: Tx, a: dict[str, Any]) -> str | None:
    brief = a.get("brief")
    if not isinstance(brief, dict):
        return None
    for p in brief.get("points", []):
        fid = (p.get("params") or {}).get("fact_id")
        if not fid:
            continue
        row = await tx.get(facts, int(fid))
        if row is None:
            return f"Unknown fact {fid}"
        order = {"confirmed": 0, "claimed": 1, "conflicting": 2, "unknown": 3}
        if order.get(p.get("fact_status", "confirmed"), 0) < order.get(row["status"], 0):
            return f"Fact {row['attribute']} is {row['status']}; it cannot be stated as {p.get('fact_status', 'confirmed')}"
    return None


async def _decision_spec(
    ctx: ToolCtx,
    tx: Tx,
    tool: Tool,
    args: BaseModel,
    answer: PermissionAnswer,
    rule: hard_rules.RuleResult,
) -> dict[str, Any]:
    approver_type = answer.approver.type if answer.approver else "team"
    approver_ref = answer.approver.ref if answer.approver else "guest_comm_de_at"
    spec: dict[str, Any] = {
        "kind": "choice",
        "title": f"Approve {tool.name.replace('_', ' ')}",
        "question": f"May the agent {tool.name.replace('_', ' ')}?",
        "why": answer.reason,
        "options": [
            {"id": "approve", "label": "Yes, go ahead"},
            {"id": "reject", "label": "No"},
        ],
        "limits": answer.limits,
    }
    if rule.force_ask:
        spec.update(rule.force_ask)
    elif tool.decision:
        spec.update(await tool.decision(ctx, tx, args, answer))
    spec["approver_type"] = spec.pop("approver_type", approver_type)
    spec["approver_ref"] = spec.pop("approver_ref", approver_ref)
    resource, _ = await base_resource(ctx, tx, args)
    spec.setdefault("reservation_id", resource.get("reservation_id"))
    spec.setdefault("unit_id", resource.get("unit_id"))
    if resource.get("property_id"):
        spec.setdefault("property_ids", [resource["property_id"]])
    return spec


def option_args(ticket: Any, base: dict[str, Any]) -> tuple[dict[str, Any] | None, str | None]:
    """Arguments for a resumed call from the decided option; ``None`` when rejected."""
    result = ticket["result"] or {}
    kind = ticket["kind"]
    if kind in ("guest_consent", "owner_consent"):
        if result.get("answer") != "yes":
            return None, f"{kind.replace('_', ' ')}: {result.get('answer')}"
        key = "consent_ticket_id" if kind == "guest_consent" else "owner_consent_ticket_id"
        if kind == "owner_consent" and "tickets" in base:
            specs = list(base["tickets"])
            repair = (ticket["decision"] or {}).get("repair") or {}
            index = repair.get("index")
            # Legacy decisions have no line reference. A fresh gate check asks for scoped terms.
            if isinstance(index, int) and 0 <= index < len(specs):
                specs[index] = {**specs[index], key: ticket["id"]}
            return {**base, "tickets": specs}, None
        patched = {**base, key: ticket["id"]}
        dec = ticket["decision"] or {}
        if (
            kind == "owner_consent"
            and dec.get("allocation_id")
            and not patched.get("allocation_id")
        ):
            patched["allocation_id"] = dec["allocation_id"]
        return patched, None
    if kind == "conditional":
        if not result.get("approve"):
            return None, "decision: not approved"
        return {
            **base,
            "decision_ticket_id": ticket["id"],
            "ceiling_eur": result.get("ceiling_eur"),
        }, None
    if kind == "amount":
        return {
            **base,
            "decision_ticket_id": ticket["id"],
            "granted_eur": result.get("amount_eur"),
        }, None
    opt_id = result.get("option_id")
    if opt_id in ("reject", "no"):
        return None, "decision: rejected"
    options = {o["id"]: o for o in (ticket["decision"] or {}).get("options", [])}
    if opt_id not in options and (
        base.get("surcharge_eur")
        or any(spec.get("surcharge_eur") for spec in base.get("tickets", []))
    ):
        return None, "Select an explicit option to authorize the vendor call-out surcharge"
    patch = (options.get(opt_id) or {}).get("args") or {}
    return {**base, **patch, "decision_ticket_id": ticket["id"]}, None
