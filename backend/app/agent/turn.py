"""The two-phase agent harness (plan sections 8 and 15).

Phase A works through each open work item (every open need in a case session, or the
fault itself in a fault session):
  1. Advance ``done`` rules in code.
  2. Pick the lane (``rule``, ``constrained``, or ``open``) in code.
  3. In ``rule`` lane, evaluate active rules in fixed order; on refusal or no progress,
     set the rule aside for this turn and drop to ``constrained``.
  4. In ``constrained`` / ``open`` lanes, call the model (or offline policy) within the
     lane's tool bounds; log rule gaps in ``constrained`` and force ``ask`` in ``open``.
  5. Stage anything said to the guest into the turn's ``TurnReply`` buffer.
  6. Rebuild the snapshot after each action and evaluate shadow rules.

Phase B sends ONE merged reply from the staged brief through the reply pipeline, which
re-reads ``cases.mode`` under a row lock so a reply in progress is never sent after a
takeover.
"""

import asyncio
import logging
import time
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from app.agent import session as sessions
from app.agent.handover import hand_over
from app.db.models import (
    agent_sessions,
    cases,
    decisions,
    faults,
    needs,
    pending_calls,
    tickets,
)
from app.db.session import Row
from app.events.stream import Audience
from app.gate import gate
from app.llm.types import ModelOutput, ToolCall
from app.ranking.score import rank_linked
from app.replies.brief import TurnReply
from app.rules import evaluator, lanes
from app.rules import store as rule_store
from app.rules.lanes import Lane
from app.rules.snapshot import FactSnapshot, build_snapshot
from app.tools.registry import ToolCtx, ToolError, registry

log = logging.getLogger(__name__)


@dataclass
class Budget:
    """At most 12 changing calls per turn (section 8); reads are cheap and capped apart."""

    tool_calls: int = 12
    reads: int = 24
    tokens: int = 80_000
    seconds: float = 90.0
    used_calls: int = 0
    used_reads: int = 0
    used_tokens: int = 0
    started: float = field(default_factory=time.monotonic)

    def ok(self) -> bool:
        return (
            self.used_calls < self.tool_calls
            and self.used_reads < self.reads
            and self.used_tokens < self.tokens
            and time.monotonic() - self.started < self.seconds
        )

    @property
    def exceeded(self) -> bool:
        return not self.ok()


def pick_tier(
    batch: list[Row], case: Row | None, need: Row | None, *, lane: Lane | None = None
) -> int:
    if any(e["kind"] == "voice_turn" for e in batch):
        return 1
    flags = set((case["flags"] if case else None) or []) | set(
        (need["flags"] if need else None) or []
    )
    if flags & {"health", "legal", "money", "danger"}:
        return 3
    tier = 2
    # Plan section 14: one tier higher for a band 1 case.
    if case is not None and int(case.get("rank_band") or 3) == 1:
        tier = min(3, tier + 1)
    return tier


async def _load(
    services: Any, session_id: int
) -> tuple[Row, Row | None, Row | None, list[Row]]:
    async with services.db.tx() as tx:
        s = await tx.get(agent_sessions, session_id)
        assert s is not None
        case = fault = None
        open_needs: list[Row] = []
        if s["subject_type"] == "case":
            case = await tx.get(cases, s["subject_id"])
            open_needs = await tx.all(
                tx.select(
                    needs, needs.c.case_id == s["subject_id"], needs.c.status == "open"
                ).order_by(needs.c.id)
            )
        else:
            fault = await tx.get(faults, s["subject_id"])
    return s, case, fault, open_needs


async def _resume_calls(ctx: ToolCtx, batch: list[Row]) -> list[dict[str, Any]]:
    """A decided ticket resumes the call that waited for it, re-checking freshness first (section 11)."""
    out = []
    for ev in batch:
        if ev["kind"] != "decision_result":
            continue
        refs = ev["refs"] or {}
        async with ctx.services.db.tx() as tx:
            pc = await tx.get(pending_calls, refs.get("pending_call_id"))
            ticket = await tx.get(tickets, refs.get("ticket_id"))
        if not pc or not ticket or pc["session_id"] != ctx.session_id:
            continue
        if refs.get("stale"):
            result = {
                "status": "stale",
                "reason": refs.get("stale_reason") or "the world changed while waiting",
                "tool": pc["tool"],
                "decision_ticket_id": ticket["id"],
            }
            await sessions.append(
                ctx.services,
                ctx.session_id,
                "tool_result",
                tool=pc["tool"],
                verdict="stale",
                raw=result,
                text=f"stale decision: {result['reason']}",
                event_id=ev["id"],
            )
            out.append(result)
            continue
        if pc["tool"] == "wait":
            result = {
                "tool": "wait",
                "status": "done",
                "decision_ticket_id": ticket["id"],
                "decision": ticket["result"],
                "options": (ticket["decision"] or {}).get("options", []),
            }
            await sessions.append(
                ctx.services,
                ctx.session_id,
                "tool_result",
                tool="wait",
                verdict="done",
                raw=result,
                text="joint decision made",
                event_id=ev["id"],
            )
            out.append(result)
            continue
        args, refusal = gate.option_args(ticket, dict(pc["args"] or {}))
        if args is None:
            result = {
                "status": "refused",
                "reason": refusal,
                "tool": pc["tool"],
                "decision_ticket_id": ticket["id"],
            }
            await sessions.append(
                ctx.services,
                ctx.session_id,
                "tool_result",
                tool=pc["tool"],
                verdict="refused",
                raw=result,
                text=refusal,
                event_id=ev["id"],
            )
            out.append(result)
            continue
        # Re-check freshness right before execution too.
        async with ctx.services.db.tx() as tx:
            stale = await gate.check_resume_freshness(tx, ctx.services, pc["tool"], args, ticket)
        if stale:
            result = {
                "status": "stale",
                "reason": stale,
                "tool": pc["tool"],
                "decision_ticket_id": ticket["id"],
            }
            await sessions.append(
                ctx.services,
                ctx.session_id,
                "tool_result",
                tool=pc["tool"],
                verdict="stale",
                raw=result,
                text=f"stale decision: {stale}",
                event_id=ev["id"],
            )
            out.append(result)
            continue
        try:
            tool = registry.get(pc["tool"])
            model = registry.validate(
                pc["tool"],
                {k: v for k, v in args.items() if k in registry.get(pc["tool"]).args.model_fields},
            )
        except ToolError as exc:
            out.append({"status": "refused", "reason": str(exc), "tool": pc["tool"]})
            continue
        ctx.resumed_ticket = ticket
        try:
            verdict = await gate.submit(ctx, tool, model, idem=f"resume:{pc['id']}:{ticket['id']}")
        finally:
            ctx.resumed_ticket = None
        out.append(
            {
                "tool": pc["tool"],
                "args": args,
                "decision_ticket_id": ticket["id"],
                **verdict.as_tool_result(),
            }
        )
    return out


async def _evaluate_item_rules(
    ctx: ToolCtx,
    item_type: str,  # "need" | "fault"
    item: Row,
    snap: FactSnapshot,
    budget: Budget,
    reply: TurnReply,
    *,
    confidence: float = 1.0,
) -> tuple[Lane, str | None, list[str] | None, set[str], list[int]]:
    """Run deterministic rules for one work item until waiting, done, or dropping to a model lane.

    Returns ``(final_lane, current_step_id, step_tools, forbidden_tools, fired_rule_ids)``.
    """
    from app.playbooks import store as playbook_store

    pb_id = item["playbook_id"] if "playbook_id" in item else None
    pb_ver_id = item["playbook_version_id"] if "playbook_version_id" in item else None
    seq = int((item["ruleset_seq"] if "ruleset_seq" in item else 0) or 0)
    step_turns = int((item["step_turns"] if "step_turns" in item else 0) or 0)
    min_conf = getattr(ctx.services.settings, "classify_min_confidence", 0.6)

    if not pb_id or not pb_ver_id:
        return Lane.OPEN, None, None, set(), []

    async with ctx.services.db.tx() as tx:
        got = await playbook_store.version(tx, pb_ver_id)
        if got is None:
            return Lane.OPEN, None, None, set(), []
        _, body = got
        all_rules = await rule_store.active_rules_for(tx, pb_id, ruleset_seq=seq)

    step_ids = [s.step_id(i) for i, s in enumerate(body.steps)]
    steps_by_id = {s.step_id(i): s for i, s in enumerate(body.steps)}
    cur_step = (
        (item["step_id"] if item_type == "need" else item["step"])
        or (step_ids[0] if step_ids else "step_0")
    )
    set_aside: set[int] = set()
    fired_ids: list[int] = []
    forbidden: set[str] = set()
    last_lane = Lane.CONSTRAINED

    # Advance done rules & evaluate matching rules in a bounded loop.
    for _ in range(4):
        if not budget.ok():
            break
        cur_step, closed, done_ids = evaluator.advance_while_done(
            step_ids, cur_step, all_rules, snap, ruleset_seq=seq
        )
        fired_ids.extend(done_ids)
        step_obj = steps_by_id.get(cur_step)
        step_rules = [r for r in all_rules if r.get("step") == cur_step]

        lane = lanes.pick_lane(
            playbook_id=pb_id,
            step_rules=step_rules,
            snap=snap,
            set_aside=set_aside,
            step_turns=step_turns,
            confidence=confidence,
            min_confidence=min_conf,
            marked_not_fit=ctx.marked_not_fit,
        )
        last_lane = lane
        ev_res = evaluator.evaluate_step(step_rules, snap, skip=set_aside)
        forbidden |= ev_res.forbidden_tools
        for say_item in ev_res.must_say:
            reply.add_say_rule(say_item, need_id=item["id"] if item_type == "need" else None)
        for mns in ev_res.must_not_say:
            if mns not in reply.must_not_say:
                reply.must_not_say.append(mns)

        if lane is not Lane.RULE or ev_res.action is None:
            break

        act = ev_res.action
        fired_ids.append(act.rule_id)
        ctx.lane = Lane.RULE.value
        ctx.rule_ids = sorted(set(ctx.rule_ids) | set(fired_ids))

        if act.kind == "gather" and act.tool:
            before_hash = snap.snapshot_hash()
            try:
                tool = registry.get(act.tool)
                args_model = registry.validate(act.tool, _hydrate_args(act.args, ctx, snap))
                await gate.run_read(ctx, tool, args_model)
                budget.used_reads += 1
            except ToolError:
                set_aside.add(act.rule_id)
                continue
            async with ctx.services.db.tx() as tx:
                snap = await build_snapshot(
                    tx, ctx.services, case=ctx.case, need=ctx.need, fault=ctx.fault, event=ctx.event
                )
            ctx.snapshot = snap.to_dict()
            ctx.snapshot_hash = snap.snapshot_hash()
            # If gather made no progress, set this rule aside so the step drops to constrained.
            if snap.snapshot_hash() == before_hash:
                set_aside.add(act.rule_id)
                continue
            set_aside.add(act.rule_id)  # fire at most once per turn
            continue

        if act.kind == "require":
            # Waiting on a prerequisite (e.g., guest verification); record waiting_on and stop.
            if item_type == "need":
                async with ctx.services.db.tx() as tx:
                    await tx.set(needs, item["id"], waiting_on=ev_res.waiting_for)
            set_aside.add(act.rule_id)
            break

        if act.kind == "escalate":
            if ctx.case is not None and ctx.mode == "agent":
                async with ctx.services.db.tx() as tx:
                    c = await tx.get(cases, ctx.case["id"])
                    if c:
                        await hand_over(
                            tx,
                            ctx.services,
                            c,
                            act.then.get("reason") or act.why or "Rule escalation",
                            team=act.then.get("team") or "guest_comm_de_at",
                        )
            set_aside.add(act.rule_id)
            break

        if act.kind == "wait":
            set_aside.add(act.rule_id)
            break

        if act.kind == "do" and act.tool:
            hydrated = _hydrate_args(act.args, ctx, snap)
            if hydrated is None:
                set_aside.add(act.rule_id)
                continue
            try:
                tool = registry.get(act.tool)
                args_model = registry.validate(act.tool, hydrated)
            except ToolError:
                set_aside.add(act.rule_id)
                continue
            verdict = await gate.submit(ctx, tool, args_model)
            budget.used_calls += 1
            set_aside.add(act.rule_id)
            if verdict.status == "pending_approval":
                break
            if verdict.status == "refused":
                # Section 8: if the gate refuses its action, set rule aside and drop to constrained.
                last_lane = Lane.CONSTRAINED
                break
            async with ctx.services.db.tx() as tx:
                snap = await build_snapshot(
                    tx, ctx.services, case=ctx.case, need=ctx.need, fault=ctx.fault, event=ctx.event
                )
            ctx.snapshot = snap.to_dict()
            ctx.snapshot_hash = snap.snapshot_hash()
            continue

    # Persist step_id, lane, step_turns, and rule fired counts.
    async with ctx.services.db.tx() as tx:
        if fired_ids:
            await rule_store.record_fired(tx, fired_ids)
        if item_type == "need":
            step_idx = step_ids.index(cur_step) if cur_step in step_ids else 0
            await tx.set(
                needs,
                item["id"],
                step=step_idx,
                step_id=cur_step,
                step_turns=step_turns + (1 if last_lane is Lane.RULE else 0),
                lane=last_lane.value,
            )
        else:
            await tx.set(
                faults,
                item["id"],
                step=cur_step,
                step_turns=step_turns + (1 if last_lane is Lane.RULE else 0),
                lane=last_lane.value,
            )

    step_obj = steps_by_id.get(cur_step)
    step_tools = list(step_obj.tools) if step_obj else None
    return last_lane, cur_step, step_tools, forbidden, fired_ids


def _hydrate_args(raw: dict[str, Any], ctx: ToolCtx, snap: FactSnapshot) -> dict[str, Any] | None:
    """Fill runtime ids (unit_id, reservation_id) into a rule's argument template."""
    args = dict(raw or {})
    if args.get("auto_vendor"):
        # Complex ticket construction with vendor matching is handled by the policy/model if needed.
        return None
    if "reservation_id" not in args and snap.meta.get("reservation_id"):
        if "kind" in args and args["kind"] in ("door_code", "backup_key", "key_box", "wifi"):
            args["reservation_id"] = snap.meta["reservation_id"]
    if "unit_id" not in args and snap.meta.get("unit_id"):
        if "lock_id" not in args and not args:
            args["unit_id"] = snap.meta["unit_id"]
    return args


async def _flush_staged_reply(ctx: ToolCtx, reply: TurnReply) -> None:
    """Phase B: send one merged reply from all work items through the reply pipeline (section 8)."""
    brief = reply.build()
    if brief is None:
        return
    from app.tools.guest import send_brief

    async with ctx.services.db.tx() as tx:
        ev_id = ctx.event["id"] if ctx.event else "none"
        await send_brief(ctx, tx, brief, idem_key=f"turn_reply:s{ctx.session_id}:e{ev_id}")


async def run_turn(
    services: Any,
    session_id: int,
    batch: list[Row],
    *,
    mode: str = "agent",
    note: str | None = None,
    observations: dict[str, Any] | None = None,
    confidence: float = 1.0,
) -> dict[str, Any]:
    from app.agent.offline import OfflinePolicy
    from app.agent.rules import apply_without_model, end_of_turn

    async with sessions.lease(services, session_id):
        s, case, fault, open_needs = await _load(services, session_id)
        need = open_needs[0] if open_needs else None
        if (
            case
            and case["status"] == "closed"
            and not any(e["kind"] in ("guest_message", "voice_turn") for e in batch)
        ):
            return {"skipped": "case closed"}
        mode = "assist" if case and case["mode"] == "person" else mode
        for ev in batch:
            await sessions.append(
                services,
                session_id,
                "event",
                text=f"[{ev['kind']}] {ev['text'] or ''}" + (f" ({note})" if note else ""),
                raw={
                    "kind": ev["kind"],
                    "refs": ev["refs"],
                    "at": ev["at"].isoformat(),
                    "by": ev["by_name"],
                    "attachments": ev["attachments"],
                },
                event_id=ev["id"],
            )

        # Step 3 & 4: Build fact snapshot (using routing's observations) and re-rank linked records.
        async with services.db.tx() as tx:
            snap = await build_snapshot(
                tx,
                services,
                case=case,
                need=need,
                fault=fault,
                observations=observations,
                event=batch[-1],
            )
            await rank_linked(
                tx,
                services,
                case_id=case["id"] if case else None,
                fault_id=fault["id"] if fault else None,
                snap=snap,
                observations=observations,
            )
            if case:
                case = await tx.get(cases, case["id"]) or case

        turn_reply = TurnReply(
            reservation_id=case["reservation_id"] if case else None,
            language=(case["language"] if case and case["language"] else "en"),
        )
        ctx = ToolCtx(
            services=services,
            session=s,
            case=case,
            fault=fault,
            event=batch[-1],
            need=need,
            mode=mode,
            situation_type=need["situation_type"] if need else (fault["family"] if fault else None),
            actor={"type": "agent", "session_id": session_id},
            snapshot=snap.to_dict(),
            snapshot_hash=snap.snapshot_hash(),
            staged_reply=turn_reply if case is not None else None,
        )

        if mode == "assist" and case:
            try:
                from app.assist.panel import assist_turn

                await assist_turn(services, case["id"], batch)
            except ImportError:
                pass

        resumed = await _resume_calls(ctx, batch)
        changed_before = await _changes(services, session_id)
        if await apply_without_model(ctx, batch, resumed):
            await end_of_turn(
                ctx, Budget(), changed=await _changes(services, session_id) > changed_before
            )
            return {"model": False}

        budget = Budget(tool_calls=4 if any(e["kind"] == "voice_turn" for e in batch) else 12)

        # Phase A: Run rules per work item (all open needs for a case, or the fault itself).
        active_lane = Lane.CONSTRAINED
        step_tools: list[str] | None = None
        forbidden_tools: set[str] = set()
        current_step_id: str | None = None
        work_items: list[tuple[str, Row]] = (
            [("need", n) for n in open_needs]
            if case is not None
            else ([("fault", fault)] if fault is not None else [])
        )
        for item_type, item in work_items:
            if item_type == "need":
                ctx.need = item
                ctx.situation_type = item["situation_type"]
            lane, step_id, tools_for_step, forb, fired = await _evaluate_item_rules(
                ctx, item_type, item, snap, budget, turn_reply, confidence=confidence
            )
            active_lane = lane
            current_step_id = step_id
            step_tools = tools_for_step
            forbidden_tools |= forb
            ctx.rule_ids = sorted(set(ctx.rule_ids) | set(fired))
        if need is not None:
            ctx.need = need
            ctx.situation_type = need["situation_type"]
        ctx.lane = active_lane.value
        ctx.force_ask = active_lane is Lane.OPEN

        # Log rule gap when constrained lane runs with no matching rule (section 8).
        if active_lane is Lane.CONSTRAINED and work_items:
            await sessions.append(
                services,
                session_id,
                "summary",
                text=f"rule_gap: playbook={ctx.situation_type} step={current_step_id}",
                raw={
                    "rule_gap": True,
                    "playbook_id": ctx.situation_type,
                    "step": current_step_id,
                    "snapshot_hash": ctx.snapshot_hash,
                },
                event_id=batch[-1]["id"],
            )

        policy = OfflinePolicy(ctx, batch, resumed)
        tier = pick_tier(batch, case, need, lane=active_lane)
        if ctx.situation_type and tier < 3 and await _tier_up(services, ctx.situation_type):
            tier += 1  # feedback: the smaller model keeps getting this situation wrong (section 23)
        if not services.llm.tiers_from(tier) and not services.settings.offline_policy:
            await sessions.append(
                services,
                session_id,
                "model",
                text="No model available; the case waits for a person.",
            )
            await end_of_turn(ctx, budget, changed=False)
            return {"model": False, "unavailable": True}

        prompt = None
        if services.llm.available(tier):
            prompt = await _prompt(services, ctx, batch)
        last_results: list[dict[str, Any]] = []
        last_tool_name: str | None = None
        while budget.ok():

            async def offline(results: list[dict[str, Any]] = last_results) -> ModelOutput:
                return await policy.next(results)

            if prompt is None:
                from app.llm.types import Prompt

                prompt = Prompt(system="offline", turns=[])
            allowed_tools = registry.for_session(
                mode,
                lane=active_lane.value if services.llm.available(tier) else None,
                step_tools=step_tools if services.llm.available(tier) else None,
                forbidden=forbidden_tools,
            )
            out = await services.llm.ask(
                tier,
                prompt,
                tools=allowed_tools,
                force_tool=services.llm.available(tier),
                offline=offline,
                session_id=session_id,
                case_id=case["id"] if case else 0,
                lane=active_lane.value,
            )
            budget.used_tokens += out.tokens_in + out.tokens_out
            await sessions.append(
                services,
                session_id,
                "model",
                text=out.text,
                raw={
                    **{k: v for k, v in out.raw.items() if not k.startswith("_")},
                    "tool_calls": [{"name": c.name, "args": c.args} for c in out.tool_calls],
                },
                model=out.model,
                tier=0 if out.offline else out.tier,
                tokens_in=out.tokens_in,
                tokens_out=out.tokens_out,
            )
            if not out.tool_calls:
                break
            if any(c.name == "finish_turn" for c in out.tool_calls):
                break
            last_tool_name = out.tool_calls[0].name
            last_results = await _run_calls(ctx, out.tool_calls, budget)
            if ctx.marked_not_fit:
                active_lane = Lane.OPEN
                ctx.lane = Lane.OPEN.value
                ctx.force_ask = True
            if not out.offline:
                from app.llm.gemini import model_turn
                from app.llm.types import Turn

                prompt.turns.append(model_turn(out))
                for call, res in zip(out.tool_calls, last_results, strict=False):
                    prompt.turns.append(
                        Turn(
                            role="tool",
                            tool_name=call.name,
                            tool_call_id=call.id or None,
                            tool_result=res,
                        )
                    )
                if any(r.get("status") == "pending_approval" for r in last_results):
                    break  # a turn never blocks; the decision wakes the session later

        # Shadow rule evaluation (plan section 15): log agreement without acting.
        if ctx.situation_type and current_step_id:
            async with services.db.tx() as tx:
                await rule_store.evaluate_shadow_rules(
                    tx, services, ctx.situation_type, current_step_id, snap, actual_tool=last_tool_name
                )

        # Phase B: send ONE merged reply from the staged brief (re-checks cases.mode under row lock).
        ctx.staged_reply = None
        if turn_reply.has_content:
            await _flush_staged_reply(ctx, turn_reply)

        changed = await _changes(services, session_id) > changed_before
        await end_of_turn(ctx, budget, changed=changed)
        if services.llm.available(1):
            # Older turns are summarised once they pass the budget (section 9).
            from app.agent.summarise import maybe_summarise

            await maybe_summarise(services, session_id)
        return {"model": True, "calls": budget.used_calls, "lane": active_lane.value}


async def _tier_up(services: Any, situation_type: str) -> bool:
    from app.db.models import feedback

    async with services.db.tx() as tx:
        return bool(
            await tx.count(
                feedback,
                feedback.c.effects.contains(
                    [{"kind": "tier_up", "situation_type": situation_type}]
                ),
            )
        )


async def _changes(services: Any, session_id: int) -> int:
    async with services.db.tx() as tx:
        return await tx.count(
            decisions, decisions.c.session_id == session_id, decisions.c.verdict == "done"
        )


async def _run_calls(ctx: ToolCtx, calls: list[ToolCall], budget: Budget) -> list[dict[str, Any]]:
    results: list[dict[str, Any] | None] = [None] * len(calls)
    reads: list[tuple[int, Any, Any]] = []
    for i, call in enumerate(calls):
        await sessions.append(
            ctx.services,
            ctx.session_id,
            "tool_call",
            tool=call.name,
            raw={"name": call.name, "args": call.args},
            text=call.name,
        )
        try:
            tool = registry.get(call.name)
            args = registry.validate(call.name, call.args)
        except ToolError as exc:
            results[i] = {"status": "error", "error": str(exc)}
            continue
        if tool.kind == "read":
            reads.append((i, tool, args))
    # Reads run directly, several in parallel.
    if reads:
        outs = await asyncio.gather(
            *(gate.run_read(ctx, t, a) for _, t, a in reads), return_exceptions=True
        )
        for (i, _, _), res in zip(reads, outs, strict=True):
            results[i] = (
                {"status": "error", "error": type(res).__name__}
                if isinstance(res, BaseException)
                else res
            )
            budget.used_reads += 1
    # Changing calls go through the gate one at a time.
    for i, call in enumerate(calls):
        if results[i] is not None:
            continue
        if not budget.ok():
            results[i] = {"status": "skipped", "reason": "turn budget spent"}
            continue
        tool = registry.get(call.name)
        args = registry.validate(call.name, call.args)
        verdict = await gate.submit(ctx, tool, args)
        results[i] = verdict.as_tool_result()
        budget.used_calls += 1
    return [r or {} for r in results]


async def _prompt(services: Any, ctx: ToolCtx, batch: list[Row]):
    from app.agent.prompt import assemble
    from app.retrieval.context_pack import build, context_items

    async with services.db.tx() as tx:
        pack = await build(
            services,
            tx,
            case=ctx.case,
            fault=ctx.fault,
            query=" ".join(e["text"] or "" for e in batch),
            session_id=ctx.session_id,
            situation_type=ctx.situation_type,
        )
        playbook = None
        if ctx.need and ctx.need["playbook_version_id"]:
            from app.playbooks import store as playbook_store

            got = await playbook_store.version(tx, ctx.need["playbook_version_id"])
            playbook = got[1].model_dump() if got else None
        s = await tx.get(agent_sessions, ctx.session_id)
        history = [dict(r) for r in await sessions.last_turns(tx, ctx.session_id, 20)]
    ctx.context_items = context_items(pack)
    return assemble(
        playbook=playbook,
        pack=pack,
        summary=s["summary"],
        history=history,
        event_text="\n".join(e["text"] or "" for e in batch),
    )


async def hand_over_case(services: Any, case_id: int, reason: str) -> None:
    async with services.db.tx() as tx:
        case = await tx.get(cases, case_id)
        if case:
            await hand_over(tx, services, case, reason)


__all__ = ["Budget", "pick_tier", "run_turn", "hand_over_case", "timedelta", "Audience"]
