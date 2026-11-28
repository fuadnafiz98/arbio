"""The gate (plan section 11).

Checks run in this order and the first failure decides: hard rules, fact status,
audience, consent, then the permission port's answer. ``allow`` runs and is logged;
``notify`` runs and a person can undo it inside the window; ``ask`` becomes a decision
ticket and the call waits; ``deny`` is refused with the reason.

Each changing call is idempotent: its key is the event id, the tool and a hash of the
arguments. A repeated call returns the first result. The tool's own rows and the tool
result in the session are written in one short transaction.
"""

import logging
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from pydantic import BaseModel

from app.agent import session as sessions
from app.db.models import cases, decisions, facts, properties, reservations, units
from app.db.session import Tx
from app.events.stream import Audience
from app.gate import hard_rules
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
        if stored and stored["verdict"] in ("done", "pending_approval"):
            raw = dict(stored["raw"] or {})
            status = raw.pop("status", stored["verdict"])
            if "result_status" in raw:
                raw["status"] = raw.pop("result_status")
            return Verdict(status=status, result=raw, decision_id=stored["decision_id"])

    async with services.db.tx() as tx:
        # 0. A case in person mode: the agent sends nothing to the guest (section 20).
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

        # 1. Hard rules.
        rule = await hard_rules.check(ctx, tx, tool.name, args)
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
        if resumed is not None and resumed["status"] == "decided":
            level = "allow" if level == "ask" else level
        elif rule.force_ask:
            level = "ask"
        elif ctx.force_ask and level in ("allow", "notify") and tool.name not in _ALWAYS_ALLOWED:
            # A trial playbook or an unknown problem: every step above allow asks (section 15/16).
            if level == "notify":
                level = "ask"

        if level == "deny":
            v = Verdict("refused", reason=answer.reason or "Denied by policy", level="deny")
            v.decision_id = await _record(
                tx, ctx, tool.name, a, verdict="refused", level="deny", answer=answer, result=None
            )
            await _append_result(tx, ctx, tool.name, idem, v)
            return v

        if level == "ask":
            spec = await _decision_spec(ctx, tx, tool, args, answer, rule)
            joint = [c for c in spec.pop("joint_case_ids", []) if c and c != ctx.case_id]
            decision_id = await _record(
                tx,
                ctx,
                tool.name,
                a,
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
                        "args": a,
                        "idem_key": idem,
                        "decision_id": decision_id,
                    }
                ],
            )
            for cid in joint:
                # One decision, several cases: each waiting session wakes when it is made.
                other = await sessions.ensure(tx, "case", cid)
                await decision_tickets.add_waiting(
                    tx, services, ticket["id"], other["id"], tool="wait", args={}, idem_key=None
                )
            v = Verdict(
                "pending_approval",
                result={
                    "approver": spec["approver_ref"],
                    "decide_by": ticket["decide_by"].isoformat() if ticket["decide_by"] else None,
                    "on_shift": [s.name for s in answer.on_shift],
                    "next_available_at": answer.next_available_at,
                },
                level="ask",
                decision_id=decision_id,
                ticket_id=ticket["id"],
            )
            await _append_result(tx, ctx, tool.name, idem, v)
            return v

        # allow / notify: run it.
        try:
            async with tx.conn.begin_nested():
                result = await tool.run(ctx, tx, args)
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


# Tools that never ask, even when a trial playbook forces asking (they only read or ask).
_ALWAYS_ALLOWED = {
    "message_guest",
    "ask_clarifying_question",
    "make_promise",
    "start_playbook",
    "advance_step",
    "switch_playbook",
    "propose_playbook_change",
    "propose_knowledge_fix",
    "mark_fact_disputed",
    "request_money_decision",
    "schedule_task",
    "reschedule_next_run",
    "cancel_task",
    "hold_unit",
    "release_hold",
}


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
        approver_type = rule.force_ask["approver_type"]
        approver_ref = rule.force_ask["approver_ref"]
        spec.update(kind=rule.force_ask["kind"], why=rule.force_ask["why"])
    if tool.decision:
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
        return {**base, key: ticket["id"]}, None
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
    patch = (options.get(opt_id) or {}).get("args") or {}
    return {**base, **patch, "decision_ticket_id": ticket["id"]}, None
