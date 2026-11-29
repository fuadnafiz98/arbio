"""The two-phase agent harness.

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

Design note: the work is done first and the guest is told once at the end, so a message
with several problems gets one merged reply built from what happened in the turn. The
cost is latency: the reply waits until every work item has stopped or run out of budget.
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
    messages,
    needs,
    pending_calls,
    tickets,
)
from app.db.session import Row, retry_deadlock
from app.events.stream import Audience
from app.gate import gate
from app.llm.types import ModelOutput, ToolCall
from app.messages.acknowledgment import ACKNOWLEDGMENT
from app.ranking.score import rank_linked
from app.replies.brief import TurnReply
from app.rules import evaluator, lanes
from app.rules import store as rule_store
from app.rules.lanes import Lane
from app.rules.snapshot import FactSnapshot, build_snapshot
from app.tickets.decisions import entry_waits_for_repair_quote
from app.tools.registry import ToolCtx, ToolError, registry

log = logging.getLogger(__name__)


@dataclass
class Budget:
    """One turn's limits: at most 12 changing calls, reads capped apart.

    The tool loop is bounded by model calls and wall-clock time. Every call re-sends the
    growing prompt, so a sum of input tokens only counts calls; ``tokens`` stays as a
    ceiling against a runaway prompt. The limits decide whether the model is asked again.
    What it already answered runs: only the cap on changing calls can skip a call.
    """

    tool_calls: int = 12
    reads: int = 24
    model_calls: int = 5
    tokens: int = 250_000
    seconds: float = 90.0
    used_calls: int = 0
    used_reads: int = 0
    used_model_calls: int = 0
    used_tokens: int = 0
    started: float = field(default_factory=time.monotonic)
    stopped: float | None = None
    # How the tool loop ended: "done" (the model finished) or "cut" (a limit ended it).
    outcome: str | None = None
    # A turn started by a scheduler check alone: nobody is waiting on it.
    background: bool = False

    def elapsed(self) -> float:
        return (self.stopped if self.stopped is not None else time.monotonic()) - self.started

    def ok(self) -> bool:
        return (
            self.used_calls < self.tool_calls
            and self.used_reads < self.reads
            and self.used_model_calls < self.model_calls
            and self.used_tokens < self.tokens
            and self.elapsed() < self.seconds
        )

    @property
    def exceeded(self) -> bool:
        """The turn ran out before the work was finished."""
        if self.outcome is not None:
            return self.outcome == "cut"
        return not self.ok()

    @property
    def last_step(self) -> bool:
        """The next model call is the last one: one call left, or most of the time gone."""
        return self.used_model_calls >= self.model_calls - 1 or self.elapsed() >= 0.6 * self.seconds

    def stop(self) -> None:
        """Freeze the clock when the tool loop ends; writing the reply is not loop time."""
        if self.stopped is None:
            self.stopped = time.monotonic()


FACT_ANSWERS = {"guest_question"}


def pick_tier(
    batch: list[Row],
    case: Row | None,
    need: Row | None,
    *,
    lane: Lane | None = None,
    assist: bool = False,
) -> int:
    """An assist turn (a person leads) stays at tier 2 or below: it only drafts suggestions."""
    if any(e["kind"] == "voice_turn" for e in batch):
        return 1
    flags = set((case["flags"] if case else None) or []) | set(
        (need["flags"] if need else None) or []
    )
    # Danger: the fixed 112 template has already reached the guest and a person takes
    # over, so the turn only files tickets and hands over. Speed matters more than depth:
    # tier 2, even when a health flag comes with it.
    if "danger" in flags:
        return 2
    if flags & {"health", "legal", "money"} and not assist:
        return 3
    tier = 2
    # A question the records answer needs a look-up, not deliberation: the small, fast tier.
    if need is not None and need["situation_type"] in FACT_ANSWERS and lane is not Lane.OPEN:
        tier = 1
    # A band 1 case goes one tier higher. We stop at tier 2: tier 3 is
    # for health, legal, money and danger (returned above) or _tier_up feedback, so an
    # urgent but plain case (a guest locked out) is not slowed by the largest model.
    if case is not None and int(case.get("rank_band") or 3) == 1:
        tier = min(2, tier + 1)
    return min(tier, 2) if assist else tier


async def _load(services: Any, session_id: int) -> tuple[Row, Row | None, Row | None, list[Row]]:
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
    """A decided ticket resumes the call that waited for it, re-checking freshness first."""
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
) -> tuple[Lane, str | None, list[str] | None, set[str], list[int], bool, FactSnapshot]:
    """Run deterministic rules for one work item until waiting, done, or dropping to a model lane.

    Returns ``(final_lane, current_step_id, step_tools, forbidden_tools, fired_rule_ids, handled, snap)``.
    """
    from app.db.models import scheduled_tasks
    from app.playbooks import store as playbook_store

    pb_id = item["playbook_id"] if "playbook_id" in item else None
    pb_ver_id = item["playbook_version_id"] if "playbook_version_id" in item else None
    seq = int((item["ruleset_seq"] if "ruleset_seq" in item else 0) or 0)
    step_turns = int((item["step_turns"] if "step_turns" in item else 0) or 0)
    min_conf = getattr(ctx.services.settings, "classify_min_confidence", 0.6)

    if not pb_id or not pb_ver_id:
        return Lane.OPEN, None, None, set(), [], False, snap

    async with ctx.services.db.tx() as tx:
        got = await playbook_store.version(tx, pb_ver_id)
        if got is None:
            return Lane.OPEN, None, None, set(), [], False, snap
        _, body = got
        all_rules = await rule_store.active_rules_for(tx, pb_id, ruleset_seq=seq)
        # "This playbook does not fit" holds for the need, not just for the turn that said it.
        not_fit = ctx.marked_not_fit or (
            item_type == "need" and await _marked_not_fit(tx, item["id"])
        )

    step_ids = [s.step_id(i) for i, s in enumerate(body.steps)]
    steps_by_id = {s.step_id(i): s for i, s in enumerate(body.steps)}
    cur_step = (item["step_id"] if item_type == "need" else item["step"]) or (
        step_ids[0] if step_ids else "step_0"
    )
    set_aside: set[int] = set()
    fired_ids: list[int] = []
    forbidden: set[str] = set()
    last_lane = Lane.CONSTRAINED
    handled = False
    did_rule_work = False

    # Advance done rules & evaluate matching rules in a bounded loop.
    for _ in range(6):
        if not budget.ok():
            break
        cur_step, closed, done_ids = evaluator.advance_while_done(
            step_ids, cur_step, all_rules, snap, ruleset_seq=seq
        )
        fired_ids.extend(done_ids)
        if closed:
            last_lane = Lane.RULE
            handled = True
            break
        step_rules = [r for r in all_rules if r.get("step") == cur_step]

        lane = lanes.pick_lane(
            playbook_id=pb_id,
            step_rules=step_rules,
            snap=snap,
            set_aside=set_aside,
            step_turns=step_turns,
            confidence=confidence,
            min_confidence=min_conf,
            marked_not_fit=not_fit,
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
            if did_rule_work and done_ids:
                last_lane = Lane.RULE
                handled = True
            break

        act = ev_res.action
        fired_ids.append(act.rule_id)
        ctx.lane = Lane.RULE.value
        ctx.rule_ids = sorted(set(ctx.rule_ids) | set(fired_ids))

        if act.kind == "gather" and act.tool:
            before_hash = snap.snapshot_hash()
            hydrated = await _hydrate_args(act.tool, act.args, ctx, snap)
            if hydrated is None:
                set_aside.add(act.rule_id)
                continue
            try:
                tool = registry.get(act.tool)
                args_model = registry.validate(act.tool, hydrated)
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
            # Waiting on a prerequisite (e.g., guest verification); trigger action if named.
            if item_type == "need":
                async with ctx.services.db.tx() as tx:
                    await tx.set(needs, item["id"], waiting_on=ev_res.waiting_for)
            if act.then.get("action") == "start_verification" and ctx.reservation_id:
                try:
                    # Started by the agent, so it waits until the guest verifies.
                    await ctx.services.auth.start_verification(
                        ctx.reservation_id,
                        "agent_request",
                        f"verify:{ctx.reservation_id}:rule:{act.rule_id}",
                    )
                except Exception:
                    log.warning("start_verification failed in require rule", exc_info=True)
            set_aside.add(act.rule_id)
            did_rule_work = True
            break

        if act.kind == "escalate":
            next_step = act.then.get("next_step")
            if isinstance(next_step, str) and next_step in steps_by_id:
                cur_step = next_step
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
            did_rule_work = True
            handled = True
            break

        if act.kind == "wait":
            minutes = int(act.then.get("minutes") or 15)
            wake_at = ctx.now() + timedelta(minutes=max(5, minutes))
            async with ctx.services.db.tx() as tx:
                await tx.insert(
                    scheduled_tasks,
                    {
                        "name": f"wait rule {act.rule_id}",
                        "handler": "wake_session",
                        "params": {
                            "session_id": ctx.session_id,
                            "case_id": ctx.case_id,
                            "fault_id": ctx.fault_id,
                            "note": act.why or f"Resume after wait rule {act.rule_id}",
                        },
                        "schedule_kind": "once",
                        "schedule_value": wake_at.isoformat(),
                        "next_run_at": wake_at,
                        "case_id": ctx.case_id,
                        "fault_id": ctx.fault_id,
                        "created_by": "agent",
                        "max_runs": 1,
                        "reason": act.why or "wait rule",
                    },
                )
            set_aside.add(act.rule_id)
            did_rule_work = True
            handled = True
            break

        if act.kind == "do" and act.tool:
            hydrated = await _hydrate_args(act.tool, act.args, ctx, snap)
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
                did_rule_work = True
                handled = True
                break
            if verdict.status == "refused":
                # If the gate refuses its action, set rule aside and drop to constrained.
                last_lane = Lane.CONSTRAINED
                handled = False
                break
            did_rule_work = True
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

    step_tools = _step_tools(body.steps, step_ids, cur_step, all_rules)
    return last_lane, cur_step, step_tools, forbidden, fired_ids, handled, snap


# Rule kinds that move a need through its steps.
_DRIVING_KINDS = {"do", "gather", "done", "require", "escalate", "wait"}


def _step_tools(
    steps: list[Any], step_ids: list[str], cur_step: str, rules: list[dict[str, Any]]
) -> list[str] | None:
    """The tools the constrained lane offers at ``cur_step``.

    A step that rules drive keeps to its own tools. A step no rule can move would hold
    the need there for good (only a ``done`` rule advances a step), so it also offers
    the tools of the steps after it: the playbook is then the boundary, not the step.
    """
    if cur_step not in step_ids:
        return None
    at = step_ids.index(cur_step)
    tools = list(steps[at].tools)
    if not any(r.get("step") == cur_step and r.get("kind") in _DRIVING_KINDS for r in rules):
        for later in steps[at + 1 :]:
            tools += [t for t in later.tools if t not in tools]
    return tools


async def _marked_not_fit(tx: Any, need_id: int) -> bool:
    from app.db.models import feedback

    return bool(
        await tx.count(
            feedback,
            feedback.c.reason == "wrong_playbook",
            feedback.c.effects.contains([{"kind": "lane_drop", "need_id": need_id}]),
        )
    )


async def _hydrate_args(
    tool_name: str, raw: dict[str, Any], ctx: ToolCtx, snap: FactSnapshot
) -> dict[str, Any] | None:
    """Fill runtime ids (unit_id, reservation_id, top-ranked vendor) into a rule's argument template."""
    args = dict(raw or {})
    if args.get("auto_vendor") and tool_name == "open_tickets":
        unit_id = args.get("unit_id") or snap.meta.get("unit_id")
        trade = args.get("trade")
        if not unit_id or not trade:
            return None
        from app.vendors import match as vendor_match

        now = ctx.now()
        async with ctx.services.db.tx() as tx:
            found = await vendor_match.find_vendors(
                tx,
                ctx.services,
                trade=trade,
                skills=list(args.get("skills") or []),
                unit_id=unit_id,
                window_from=now,
                window_to=now + timedelta(hours=8),
            )
        candidates = found.get("candidates") or []
        if not candidates:
            return None
        top = candidates[0]
        avail = top.get("availability") or {}
        surcharge = avail.get("callout_eur") if avail.get("mode") == "emergency" else None
        spec: dict[str, Any] = {
            "type": "fact_check" if args.get("proof_type") == "reading" else "job",
            "title": args.get("title") or f"{trade} job",
            "body": args.get("body") or args.get("title") or f"{trade} job",
            "owner_type": "vendor",
            "vendor_id": top["vendor_id"],
            "vendor_reason": "top_ranked_rule",
            "trade": trade,
            "skills": list(args.get("skills") or []),
            "unit_id": unit_id,
            "proof_type": args.get("proof_type") or "staff_note",
            "candidates": candidates[:5],
        }
        if surcharge:
            spec["surcharge_eur"] = surcharge
        return {"tickets": [spec]}
    if "reservation_id" not in args and snap.meta.get("reservation_id"):
        if "kind" in args and args["kind"] in ("door_code", "backup_key", "key_box", "wifi"):
            args["reservation_id"] = snap.meta["reservation_id"]
    if "unit_id" not in args and snap.meta.get("unit_id"):
        if "lock_id" not in args and not args:
            args["unit_id"] = snap.meta["unit_id"]
    return args


async def _flush_staged_reply(
    ctx: ToolCtx, reply: TurnReply, *, yield_to_guest: bool = False
) -> None:
    """Phase B: send one merged reply from all work items through the reply pipeline.

    With ``yield_to_guest`` (a background-only turn) the pipeline checks again right before
    sending whether the guest wrote meanwhile; if so nothing is sent and the turn yields.
    """
    brief = reply.build()
    if brief is None:
        return
    if ctx.intake_acknowledged:
        points = [point for point in brief.points if point.key != "ack"]
        if not points:
            return
        brief = brief.model_copy(update={"points": points})
    from app.tools.guest import send_brief

    async with ctx.services.db.tx() as tx:
        ev_id = ctx.event["id"] if ctx.event else "none"
        result = await send_brief(
            ctx,
            tx,
            brief,
            idem_key=f"turn_reply:s{ctx.session_id}:e{ev_id}",
            yield_to_guest=yield_to_guest,
        )
    status = result.get("status")
    if status == "superseded" and ctx.event is not None:
        await _yield_to_guest(
            ctx.services,
            ctx.session_id,
            [ctx.event],
            note="yielded: guest wrote; staged reply not sent",
        )
    if status in ("blocked", "needs_staff"):
        # The guest did not get this reply; end_of_turn sends a holding message instead.
        ctx.reply_held = True
        await sessions.append(
            ctx.services,
            ctx.session_id,
            "tool_result",
            tool="message_guest",
            verdict="held",
            raw=result,
            text=f"reply held ({status}); draft {result.get('draft_id')}",
            event_id=ctx.event["id"] if ctx.event else None,
        )


def _background_only(batch: list[Row], case: Row | None) -> bool:
    """A turn on a stay's case whose events all come from the background queue."""
    if case is None or not case["reservation_id"] or not batch:
        return False
    return all(e.get("queue") == "background" for e in batch)


async def _guest_wrote(services: Any, batch: list[Row], case: Row | None) -> bool:
    """A background turn whose guest has written a message that is not answered yet."""
    if case is None or not _background_only(batch, case):
        return False
    from app.events.queue import guest_event_pending

    async with services.db.tx() as tx:
        return await guest_event_pending(tx, case["reservation_id"], now=services.now())


async def _yield_to_guest(
    services: Any, session_id: int, batch: list[Row], *, note: str = "yielded: guest wrote"
) -> None:
    """Stop a background turn before it sends anything; the worker queues its events again.

    The live turn answers the guest first. The staged reply is dropped with this turn;
    calls already made stay in the session history and tickets dedupe on their goal_key.
    """
    await sessions.append(services, session_id, "summary", text=note, event_id=batch[-1]["id"])
    raise sessions.SessionBusy(str(session_id))


async def run_turn(
    services: Any,
    session_id: int,
    batch: list[Row],
    *,
    mode: str = "agent",
    note: str | None = None,
    observations: dict[str, Any] | None = None,
    confidence: float = 1.0,
    need_ids: list[int] | None = None,
) -> dict[str, Any]:
    from app.agent.offline import OfflinePolicy
    from app.agent.rules import apply_without_model, end_of_turn, request_missing_entry_consent

    async with sessions.lease(services, session_id):
        s, case, fault, open_needs = await _load(services, session_id)
        if await _guest_wrote(services, batch, case):
            await _yield_to_guest(services, session_id, batch)
        # The needs this event is about come first: the turn works on them, not on
        # whichever need happens to be the oldest one still open.
        focus = set(need_ids or []) | await _event_need_ids(services, batch)
        open_needs.sort(key=lambda n: (n["id"] not in focus, n["id"]))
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

        # Retry the snapshot and ranks without repeating the event append or later tool calls.
        async def snapshot_and_rank() -> tuple[FactSnapshot, Row | None, bool]:
            async with services.db.tx() as tx:
                intake_acknowledged = bool(
                    case
                    and await tx.count(
                        messages,
                        messages.c.case_id == case["id"],
                        messages.c.event_id.in_([event["id"] for event in batch]),
                        messages.c.category == ACKNOWLEDGMENT,
                    )
                )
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
                ranked_case = (await tx.get(cases, case["id"]) or case) if case else None
                return snap, ranked_case, intake_acknowledged

        snap, case, intake_acknowledged = await retry_deadlock(snapshot_and_rank)

        # A guest who asks for a person gets one: code decides that, not the model. The
        # turn still does its work and replies; the case changes hands when it ends.
        asks_person = (
            "The guest asks for a person"
            if case is not None
            and any(e["kind"] in GUEST_EVENTS for e in batch)
            and snap.get("guest.asks_for_person") is True
            else None
        )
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
            intake_acknowledged=intake_acknowledged,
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
                ctx,
                Budget(),
                changed=await _changes(services, session_id) > changed_before,
                handover=asks_person,
            )
            return {"model": False}

        assist = mode == "assist"
        budget = Budget(
            tool_calls=4 if any(e["kind"] == "voice_turn" for e in batch) else 12,
            model_calls=int(
                getattr(services.settings, "assist_turn_model_calls", 3)
                if assist
                else getattr(services.settings, "turn_model_calls", 5)
            ),
            seconds=float(
                getattr(services.settings, "assist_turn_seconds", 45.0)
                if assist
                else getattr(services.settings, "turn_seconds", 90.0)
            ),
            background=all(e["kind"] == "finding" for e in batch),
        )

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
        unhandled_items: list[tuple[str, Row, Lane, str | None, list[str] | None]] = []
        for item_type, item in work_items:
            if item_type == "need":
                ctx.need = item
                ctx.situation_type = item["situation_type"]
            lane, step_id, tools_for_step, forb, fired, handled, snap = await _evaluate_item_rules(
                ctx, item_type, item, snap, budget, turn_reply, confidence=confidence
            )
            forbidden_tools |= forb
            ctx.rule_ids = sorted(set(ctx.rule_ids) | set(fired))
            if not handled:
                unhandled_items.append((item_type, item, lane, step_id, tools_for_step))
            elif current_step_id is None:
                active_lane = lane
                current_step_id = step_id
                step_tools = tools_for_step

        if unhandled_items:
            first_type, first_item, active_lane, current_step_id, step_tools = unhandled_items[0]
            if first_type == "need":
                ctx.need = first_item
                ctx.situation_type = first_item["situation_type"]
        elif need is not None:
            ctx.need = need
            ctx.situation_type = need["situation_type"]
        ctx.lane = active_lane.value
        ctx.force_ask = active_lane is Lane.OPEN

        # Log rule gap when constrained lane runs with no matching rule.
        if active_lane is Lane.CONSTRAINED and unhandled_items:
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

        skip_model = bool(work_items) and not unhandled_items and active_lane is Lane.RULE
        last_tool_name: str | None = None
        last_calls: list[ToolCall] = []
        last_results: list[dict[str, Any]] = []
        if not skip_model:
            from app.llm.gemini import model_turn
            from app.llm.types import Prompt, Turn

            policy = OfflinePolicy(ctx, batch, resumed)
            tier = pick_tier(batch, case, ctx.need, lane=active_lane, assist=assist)
            if (
                not assist
                and ctx.situation_type
                and tier < 3
                and await _tier_up(services, ctx.situation_type)
            ):
                tier += 1  # feedback: the smaller model keeps getting this situation wrong
            if not services.llm.tiers_from(tier) and not services.settings.offline_policy:
                await sessions.append(
                    services,
                    session_id,
                    "model",
                    text="No model available; the case waits for a person.",
                )
                await end_of_turn(ctx, budget, changed=False)
                return {"model": False, "unavailable": True}

            # A check whose whole plan is written in code runs without the model.
            code_only = services.settings.offline_policy and _code_only(case, open_needs, batch)
            use_model = services.llm.available(tier) and not code_only
            prompt = await _prompt(services, ctx, batch) if use_model else None
            told_last_step = False
            while budget.ok():
                if await _guest_wrote(services, batch, case):
                    await _yield_to_guest(services, session_id, batch)

                async def offline(results: list[dict[str, Any]] = last_results) -> ModelOutput:
                    return await policy.next(results)

                if prompt is None:
                    prompt = Prompt(system="offline", turns=[])
                # The last call of a turn is for the guest: no more reads, reply now.
                last_step = use_model and budget.used_model_calls > 0 and budget.last_step
                if last_step and not told_last_step:
                    prompt.turns.append(Turn(role="user", text=LAST_STEP[mode == "assist"]))
                    told_last_step = True
                allowed_tools = registry.for_session(
                    mode,
                    "case" if case is not None else "fault",
                    lane=active_lane.value if use_model else None,
                    step_tools=step_tools if use_model else None,
                    forbidden=forbidden_tools,
                    last_step=last_step,
                )
                if (
                    use_model
                    and ctx.situation_type == "something_broken"
                    and any(tool.name == "ask_guest_consent" for tool in allowed_tools)
                ):
                    async with services.db.tx() as tx:
                        quote_pending = await entry_waits_for_repair_quote(tx, ctx.need)
                    if quote_pending:
                        allowed_tools = [
                            tool for tool in allowed_tools if tool.name != "ask_guest_consent"
                        ]
                out = await services.llm.ask(
                    tier,
                    prompt,
                    tools=allowed_tools,
                    force_tool=use_model,
                    offline=offline,
                    session_id=session_id,
                    case_id=case["id"] if case else 0,
                    lane=active_lane.value,
                    code_only=code_only,
                    deadline=budget.started + budget.seconds,
                    step_down=True,
                )
                budget.used_tokens += out.tokens_in + out.tokens_out
                if not out.offline:
                    budget.used_model_calls += 1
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
                # ``finish_turn`` ends the turn after the calls that came with it have run.
                calls = [c for c in out.tool_calls if c.name != "finish_turn"]
                finishing = len(calls) != len(out.tool_calls)
                if not calls:
                    budget.outcome = "done"
                    break
                last_tool_name = calls[0].name
                last_calls = calls
                last_results = await _run_calls(ctx, calls, budget)
                if ctx.marked_not_fit:
                    active_lane = Lane.OPEN
                    ctx.lane = Lane.OPEN.value
                    ctx.force_ask = True
                if out.offline:
                    continue
                if finishing or _ends_turn(calls, last_results):
                    skipped = any(r.get("status") == "skipped" for r in last_results)
                    budget.outcome = "cut" if skipped else "done"
                    break
                prompt.turns.append(model_turn(out))
                for call, res in zip(calls, last_results, strict=False):
                    prompt.turns.append(
                        Turn(
                            role="tool",
                            tool_name=call.name,
                            tool_call_id=call.id or None,
                            tool_result=res,
                        )
                    )
            else:
                budget.outcome = "cut"  # a limit ended the loop, not the model
        budget.stop()
        if mode == "agent" and case is not None and not turn_reply.has_content:
            await _stage_pending_inventory(ctx, batch, turn_reply, last_calls, last_results)

        # Shadow rule evaluation: log agreement without acting.
        if ctx.situation_type and current_step_id:
            staged_text = " ".join(p.text_en or "" for p in turn_reply.points).strip() or None
            async with services.db.tx() as tx:
                await rule_store.evaluate_shadow_rules(
                    tx,
                    services,
                    ctx.situation_type,
                    current_step_id,
                    snap,
                    actual_tool=last_tool_name,
                    actual_reply=staged_text,
                )

        # Phase B: send ONE merged reply from the staged brief (re-checks cases.mode under row lock).
        if await _guest_wrote(services, batch, case):
            ctx.staged_reply = None
            await _yield_to_guest(services, session_id, batch)
        await request_missing_entry_consent(ctx)
        ctx.staged_reply = None
        if turn_reply.has_content and case is not None:
            # A fault session has no guest of its own: its news reaches each affected
            # stay through that stay's case, never through a reply staged here.
            try:
                await _flush_staged_reply(
                    ctx, turn_reply, yield_to_guest=_background_only(batch, case)
                )
            except ToolError as exc:
                await sessions.append(
                    services,
                    session_id,
                    "tool_result",
                    tool="message_guest",
                    verdict="refused",
                    raw={"status": "refused", "reason": str(exc)},
                    text=f"reply not sent: {exc}",
                    event_id=batch[-1]["id"],
                )

        changed = await _changes(services, session_id) > changed_before
        await end_of_turn(ctx, budget, changed=changed, handover=asks_person)
        if services.llm.available(1):
            # Older turns are summarised once they pass the budget.
            from app.agent.summarise import maybe_summarise

            await maybe_summarise(services, session_id)
        return {"model": not skip_model, "calls": budget.used_calls, "lane": active_lane.value}


# Playbooks a scheduler check starts and whose plan is fully written as a code handler.
CODE_FIRST = {"weather_prep", "device_readiness"}
GUEST_EVENTS = {"guest_message", "voice_turn"}
# A reply through one of these answers the guest: the turn ends with it.
REPLY_TOOLS = {"message_guest", "ask_clarifying_question", "ask_guest_consent", "send_credential"}
LAST_STEP = {
    False: (
        "This is the last step of this turn. Do not read anything else. Call message_guest "
        "now with what you know and what happens next (a clock time for the next update), "
        "together with any last action you still need."
    ),
    True: (
        "This is the last step of this turn. Do not read anything else. Make the last "
        "calls you still need for the colleague who holds this case."
    ),
}


def _answers_guest(batch: list[Row]) -> bool:
    """The batch is a guest's message, or a finding that one went unanswered."""
    return any(
        e["kind"] in GUEST_EVENTS
        or (e["kind"] == "finding" and (e["refs"] or {}).get("check") == "unanswered")
        for e in batch
    )


async def _stage_pending_inventory(
    ctx: ToolCtx,
    batch: list[Row],
    turn_reply: TurnReply,
    calls: list[ToolCall],
    results: list[dict[str, Any]],
) -> None:
    """An item request now waits for the owner: the guest hears it and when they hear back.

    The model often ends its turn on the pending call without a reply; the offline
    policy stages the same point.
    """
    if not _answers_guest(batch):
        return
    pending = next(
        (
            (c, r)
            for c, r in zip(calls, results, strict=False)
            if r.get("status") == "pending_approval" and r.get("allocation_id")
        ),
        None,
    )
    if pending is None:
        return
    from datetime import datetime

    from app.agent.offline import _extra_label
    from app.db.models import inventory_allocations, inventory_items
    from app.replies.brief import Brief, BriefPromise, Point
    from app.timeutil import DEFAULT_ZONE

    call, res = pending
    async with ctx.services.db.tx() as tx:
        alloc = await tx.get(inventory_allocations, int(res["allocation_id"]))
        item_id = (alloc["item_id"] if alloc else None) or call.args.get("item_id")
        item = await tx.get(inventory_items, int(item_id)) if item_id else None
    label = _extra_label(item["name"] if item else "item")
    by_raw = res.get("decide_by")
    by = datetime.fromisoformat(by_raw) if by_raw else ctx.now() + timedelta(hours=2)
    need_id = (alloc["need_id"] if alloc else None) or (ctx.need["id"] if ctx.need else None)
    turn_reply.add_brief(
        Brief(
            kind="update",
            need_ids=[need_id] if need_id else [],
            points=[
                Point(
                    key="inventory_pending_approval",
                    params={"item": label, "by": by.isoformat()},
                    text_en=(
                        f"We have {label} available on request and are checking with the "
                        f"property owner for approval. We will update you by "
                        f"{by.astimezone(DEFAULT_ZONE):%H:%M}."
                    ),
                    need_id=need_id,
                    fact_status="unknown",
                )
            ],
            promises=[BriefPromise(text=f"Update on {label}", due_at=by)],
            next_update_at=by,
        )
    )


def _code_only(case: Row | None, open_needs: list[Row], batch: list[Row]) -> bool:
    return (
        case is not None
        and bool(open_needs)
        and all(n["situation_type"] in CODE_FIRST for n in open_needs)
        and not any(e["kind"] in GUEST_EVENTS for e in batch)
    )


def _ends_turn(calls: list[ToolCall], results: list[dict[str, Any]]) -> bool:
    """The guest has their reply, or a person now decides: asking the model again adds nothing."""
    if any(r.get("status") == "pending_approval" for r in results):
        return True  # a turn never blocks; the decision wakes the session later
    replied = any(
        c.name in REPLY_TOOLS and r.get("status") == "done"
        for c, r in zip(calls, results, strict=False)
    )
    failed = any(r.get("status") in ("refused", "error", "skipped") for r in results)
    return replied and not failed


async def _event_need_ids(services: Any, batch: list[Row]) -> set[int]:
    """Needs an event names itself: directly, or through the ticket it is about."""
    out: set[int] = set()
    ticket_ids: set[int] = set()
    for ev in batch:
        refs = ev["refs"] or {}
        try:
            if refs.get("need_id"):
                out.add(int(refs["need_id"]))
            if ev["kind"] in ("decision_result", "ticket_update") and refs.get("ticket_id"):
                ticket_ids.add(int(refs["ticket_id"]))
        except (TypeError, ValueError):
            continue
    if ticket_ids:
        async with services.db.tx() as tx:
            for t in await tx.all(tx.select(tickets, tickets.c.id.in_(ticket_ids))):
                if t["need_id"]:
                    out.add(int(t["need_id"]))
    return out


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
        if budget.used_calls >= budget.tool_calls:
            # Written down, so the next turn and the hand-over card show what was planned.
            results[i] = {"status": "skipped", "reason": "turn limit on changing calls reached"}
            await sessions.append(
                ctx.services,
                ctx.session_id,
                "tool_result",
                tool=call.name,
                verdict="skipped",
                raw={**results[i], "args": call.args},
                text=f"{call.name} not run: {results[i]['reason']}",
            )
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
        if ctx.intake_acknowledged:
            pack["intake_acknowledged"] = True
        playbook = None
        if ctx.need and ctx.need["playbook_version_id"]:
            from app.playbooks import store as playbook_store

            got = await playbook_store.version(tx, ctx.need["playbook_version_id"])
            playbook = got[1].model_dump() if got else None
        s = await tx.get(agent_sessions, ctx.session_id)
        history = [dict(r) for r in await sessions.last_turns(tx, ctx.session_id, 20)]
    from app.api.uploads import load_attachment_images

    ctx.context_items = context_items(pack)
    all_attachments = [a for e in batch for a in (e["attachments"] or [])]
    return assemble(
        playbook=playbook,
        pack=pack,
        summary=s["summary"],
        history=history,
        event_text="\n".join(e["text"] or "" for e in batch),
        images=load_attachment_images(services, all_attachments),
    )


async def hand_over_case(services: Any, case_id: int, reason: str) -> None:
    async with services.db.tx() as tx:
        case = await tx.get(cases, case_id)
        if case:
            await hand_over(tx, services, case, reason)


__all__ = ["Budget", "pick_tier", "run_turn", "hand_over_case", "timedelta", "Audience"]
