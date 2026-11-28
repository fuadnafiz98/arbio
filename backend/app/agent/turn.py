"""The harness: one turn of one session (plan section 8).

1. Take the session's lease and append the event.
2. Decide whether a model is needed at all; code applies heartbeats and status changes.
3. Build the context pack, pick the tier, assemble the prompt.
4. Call the model (or the offline policy). It returns text, tool calls, or both.
5. Validate each call; reads run directly (several in parallel), changing calls go
   through the gate one at a time and come back done, pending_approval or refused.
6. Append every result and call again, until no more calls or the budget is spent.
7. End-of-turn checks by code: every open need has a next step or a wait, a guest who
   is owed a reply gets one, a next wake is scheduled, closing rules.
8. Write the decision record and release the lease.

Each step is its own short transaction, published to the stream as it happens.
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


def pick_tier(batch: list[Row], case: Row | None, need: Row | None) -> int:
    if any(e["kind"] == "voice_turn" for e in batch):
        return 1
    flags = set((case["flags"] if case else None) or []) | set(
        (need["flags"] if need else None) or []
    )
    if flags & {"health", "legal", "money", "danger"}:
        return 3
    return 2


async def _load(services: Any, session_id: int) -> tuple[Row, Row | None, Row | None, Row | None]:
    async with services.db.tx() as tx:
        s = await tx.get(agent_sessions, session_id)
        assert s is not None
        case = fault = need = None
        if s["subject_type"] == "case":
            case = await tx.get(cases, s["subject_id"])
            need = await tx.first(
                tx.select(
                    needs, needs.c.case_id == s["subject_id"], needs.c.status == "open"
                ).order_by(needs.c.id)
            )
        else:
            fault = await tx.get(faults, s["subject_id"])
    return s, case, fault, need


async def _resume_calls(ctx: ToolCtx, batch: list[Row]) -> list[dict[str, Any]]:
    """A decided ticket resumes the call that waited for it."""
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


async def run_turn(
    services: Any,
    session_id: int,
    batch: list[Row],
    *,
    mode: str = "agent",
    note: str | None = None,
) -> dict[str, Any]:
    from app.agent.offline import OfflinePolicy
    from app.agent.rules import apply_without_model, end_of_turn

    async with sessions.lease(services, session_id):
        s, case, fault, need = await _load(services, session_id)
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
        )
        if need:
            async with services.db.tx() as tx:
                from app.playbooks import store as playbook_store

                got = (
                    await playbook_store.version(tx, need["playbook_version_id"])
                    if need["playbook_version_id"]
                    else None
                )
                ctx.force_ask = (
                    bool(got and got[0]["status"] == "trial")
                    or need["situation_type"] == "default_unknown"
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
        policy = OfflinePolicy(ctx, batch, resumed)
        tier = pick_tier(batch, case, need)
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
        while budget.ok():

            async def offline(results: list[dict[str, Any]] = last_results) -> ModelOutput:
                return await policy.next(results)

            if prompt is None:
                from app.llm.types import Prompt

                prompt = Prompt(system="offline", turns=[])
            out = await services.llm.ask(
                tier,
                prompt,
                tools=registry.for_session(mode),
                offline=offline,
                session_id=session_id,
                case_id=case["id"] if case else 0,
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
            last_results = await _run_calls(ctx, out.tool_calls, budget)
            if not out.offline:
                from app.llm.types import Turn

                prompt.turns.append(Turn(role="model", text=out.text, tool_calls=out.tool_calls))
                for call, res in zip(out.tool_calls, last_results, strict=False):
                    prompt.turns.append(Turn(role="tool", tool_name=call.name, tool_result=res))
                if any(r.get("status") == "pending_approval" for r in last_results):
                    break  # a turn never blocks; the decision wakes the session later
        changed = await _changes(services, session_id) > changed_before
        await end_of_turn(ctx, budget, changed=changed)
        if services.llm.available(1):
            # Older turns are summarised once they pass the budget (section 9).
            from app.agent.summarise import maybe_summarise

            await maybe_summarise(services, session_id)
        return {"model": True, "calls": budget.used_calls}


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
