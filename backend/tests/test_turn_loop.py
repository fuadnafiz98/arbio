"""The tool loop of a turn: what runs, when it stops, and that the guest always hears back.

The provider call is scripted (as in ``test_model_voice_stream``); the harness around it
is the real code.
"""

import json

import pytest
from pydantic import SecretStr

from app.agent.prompt import fit_pack
from app.agent.turn import Budget, _run_calls, _step_tools, pick_tier
from app.db.models import cases, events, faults, messages, needs, session_messages, tickets
from app.events.worker import drain
from app.llm import gemini
from app.llm.types import ModelOutput, ToolCall
from app.replies.pipeline import settle_scoring
from app.scheduler.handlers import HANDLERS
from app.tools.registry import registry
from tests.conftest import SERVICE, actor
from tests.test_engine import ctx_for

pytestmark = pytest.mark.anyio
HANNAH = "rsv-ab1caa1e96cf"  # arrives on 1 December
SARAH = "rsv-03585cf0370c"
ANSWER = {
    "brief": {
        "points": [
            {
                "key": "custom",
                "params": {"text": "Check-in is from 15:00."},
                "text_en": "Check-in is from 15:00.",
            }
        ]
    }
}


def use_model(services, monkeypatch, turn, *, situation="guest_question"):
    """Switch the model on and script it. ``turn(prompt, tools, n)`` returns the n-th tool calls."""
    monkeypatch.setattr(services.settings, "llm_enabled", True)
    services.settings.gemini_api_key = SecretStr("test-key")
    seen: list[dict] = []

    async def scripted(api_key, model, tier, prompt, tools, schema, *, force_tool, seed, **kw):
        if schema is not None and schema.__name__ == "SplitResult":
            data = schema.model_validate(
                {
                    "language": "en",
                    "flags": [],
                    "needs": [{"summary": "A question", "situation_type": situation}],
                }
            )
            return ModelOutput(
                text=data.model_dump_json(), tool_calls=[], model=model, tier=tier, data=data
            )
        if tools is None:
            raise RuntimeError("drafts and critics use the offline writers in this test")
        seen.append({"prompt": prompt, "tools": [t.name for t in tools], "tier": tier, **kw})
        return ModelOutput(
            text=None,
            tool_calls=turn(prompt, tools, len(seen)),
            model=model,
            tier=tier,
            tokens_in=1000,
            tokens_out=50,
            raw={"candidates": []},
        )

    monkeypatch.setattr(gemini, "generate", scripted)
    return seen


async def guest_says(client, services, rid, text):
    r = await client.post(
        "/api/v1/guest/messages",
        json={"text": text},
        headers=actor("guest", "g", reservation_ids=[rid]),
    )
    assert r.status_code == 202, r.text
    await drain(services)
    await settle_scoring()
    async with services.db.tx() as tx:
        case = await tx.first(tx.select(cases, cases.c.reservation_id == rid))
        out = await tx.all(
            tx.select(messages, messages.c.case_id == case["id"], messages.c.direction == "out")
        )
        handovers = await tx.all(
            tx.select(tickets, tickets.c.case_id == case["id"], tickets.c.type == "handover")
        )
    return case, out, handovers


async def test_a_reply_ends_the_turn_and_the_stay_is_in_the_context(app_client, monkeypatch):
    client, services = app_client
    seen = use_model(
        services, monkeypatch, lambda prompt, tools, n: [ToolCall("message_guest", ANSWER)]
    )
    case, out, handovers = await guest_says(client, services, HANNAH, "What time is check-in?")

    assert len(seen) == 1, "a sent reply must not cost a second model call"
    assert any("15:00" in (m["text"] or "") for m in out)
    assert case["mode"] == "agent" and not handovers
    context = next(t.text for t in seen[0]["prompt"].turns if t.text and "Case state" in t.text)
    stay = json.loads(context.split("\n", 1)[1])["stay"]
    assert stay["reservation_id"] == HANNAH and stay["check_in_time"] and stay["arrival"]
    # A step is never a dead end: it can look things up and it can answer.
    assert {"message_guest", "get_stay", "get_facts", "finish_turn"} <= set(seen[0]["tools"])
    assert seen[0]["thinking_level"] == "low"


async def test_calls_that_come_with_finish_turn_still_run(app_client, monkeypatch):
    client, services = app_client
    seen = use_model(
        services,
        monkeypatch,
        lambda prompt, tools, n: [ToolCall("message_guest", ANSWER), ToolCall("finish_turn", {})],
    )
    case, out, _ = await guest_says(client, services, HANNAH, "What time is check-in?")

    assert len(seen) == 1
    assert any("15:00" in (m["text"] or "") for m in out), (
        "the reply beside finish_turn was dropped"
    )


async def test_last_step_has_no_reads_and_a_cut_turn_still_answers(app_client, monkeypatch):
    client, services = app_client
    services.settings.turn_model_calls = 2
    seen = use_model(
        services, monkeypatch, lambda prompt, tools, n: [ToolCall("get_stay", {})]
    )  # a model that only ever reads
    case, out, handovers = await guest_says(client, services, HANNAH, "What time is check-in?")

    assert len(seen) == 2
    assert "get_stay" in seen[0]["tools"]
    assert "get_stay" not in seen[1]["tools"] and "message_guest" in seen[1]["tools"]
    assert any(t.text and "last step" in t.text for t in seen[1]["prompt"].turns)
    # The limit ended the turn: the guest is told who has it and until when, then a person leads.
    assert out, "a turn that ran out of budget left the guest without a word"
    assert any("at the latest" in (m["text"] or "") for m in out)
    assert case["mode"] == "person"
    assert [h["title"] for h in handovers] == ["Take over: turn budget spent"]


async def test_what_the_model_returned_runs_even_when_time_is_up(app_client):
    _, services = app_client
    ctx = await ctx_for(services, SARAH)
    promise = ToolCall(
        "make_promise", {"text": "We call you back.", "due_at": "2026-11-28T12:00:00+01:00"}
    )

    late = Budget(seconds=0)  # the model call itself used up the time
    results = await _run_calls(ctx, [promise], late)
    assert results[0]["status"] == "done"

    capped = Budget(tool_calls=0)  # only the cap on changing calls skips one
    results = await _run_calls(ctx, [promise], capped)
    assert results[0]["status"] == "skipped"
    async with services.db.tx() as tx:
        logged = await tx.all(
            tx.select(
                session_messages,
                session_messages.c.session_id == ctx.session_id,
                session_messages.c.verdict == "skipped",
            )
        )
    assert [row["tool"] for row in logged] == ["make_promise"]  # visible to the next turn


def test_budget_tells_a_finished_turn_from_a_cut_one():
    done = Budget(model_calls=1, used_model_calls=1, outcome="done")
    assert not done.ok() and not done.exceeded  # ended on its last allowed call, by itself
    assert Budget(outcome="cut").exceeded
    assert Budget(seconds=0).exceeded  # never ran the loop: the limits decide
    assert not Budget(model_calls=5).last_step
    assert Budget(model_calls=5, used_model_calls=4).last_step


def test_a_records_question_uses_the_fast_tier():
    from app.rules.lanes import Lane

    msg = [{"kind": "guest_message"}]
    question = {"situation_type": "guest_question", "flags": []}
    case = {"flags": [], "rank_band": 3}
    assert pick_tier(msg, case, question, lane=Lane.CONSTRAINED) == 1
    assert pick_tier(msg, case, question, lane=Lane.OPEN) == 2  # the playbook did not fit
    assert pick_tier(msg, {"flags": [], "rank_band": 1}, question, lane=Lane.CONSTRAINED) == 2
    assert pick_tier(msg, {"flags": ["money"], "rank_band": 3}, question) == 3
    # Danger turns run on tier 2: the 112 template already went out (ISSUE.md, issue 2).
    assert pick_tier(msg, {"flags": ["danger", "health"], "rank_band": 1}, question) == 2
    broken = {"situation_type": "something_broken", "flags": []}
    assert pick_tier(msg, case, broken, lane=Lane.CONSTRAINED) == 2
    # A person leads: the assist turn only drafts suggestions, so it never goes past tier 2.
    health = {"flags": ["health", "needs_person"], "rank_band": 1}
    assert pick_tier(msg, health, broken, lane=Lane.CONSTRAINED) == 3
    assert pick_tier(msg, health, broken, lane=Lane.CONSTRAINED, assist=True) == 2
    assert pick_tier(msg, case, question, lane=Lane.CONSTRAINED, assist=True) == 1
    band1 = {"flags": [], "rank_band": 1}
    assert pick_tier(msg, band1, broken, lane=Lane.OPEN, assist=True) == 2


def test_tools_by_lane_and_step():
    def names(*a, **kw):
        return {t.name for t in registry.for_session(*a, **kw)}

    step = ["get_jobs", "find_availability"]  # a step of reads only
    agent = names("agent", "case", lane="constrained", step_tools=step)
    assert {"get_jobs", "get_stay", "message_guest", "make_promise"} <= agent
    assert "open_tickets" not in agent and "move_reservation" not in agent
    last = names("agent", "case", lane="constrained", step_tools=step, last_step=True)
    assert "message_guest" in last and not last & {"get_jobs", "get_stay", "playbook_does_not_fit"}
    assert "message_guest" not in names("assist", "case", lane="constrained", step_tools=step)
    assert "message_guest" not in names("agent", "fault", lane="constrained", step_tools=step)
    assert "message_guest" not in names(
        "agent", "case", lane="constrained", step_tools=step, forbidden={"message_guest"}
    )


def test_a_step_no_rule_can_leave_offers_the_later_steps_tools():
    class Step:
        def __init__(self, *tools):
            self.tools = list(tools)

    steps = [Step("get_jobs"), Step("move_job", "message_guest"), Step("request_money_decision")]
    ids = ["check", "move", "pay"]
    assert _step_tools(steps, ids, "check", []) == [
        "get_jobs",
        "move_job",
        "message_guest",
        "request_money_decision",
    ]
    # ``never`` and ``say`` rules do not move a step either.
    assert "move_job" in _step_tools(steps, ids, "check", [{"step": "check", "kind": "never"}])
    driven = [{"step": "check", "kind": "done"}]
    assert _step_tools(steps, ids, "check", driven) == ["get_jobs"]
    assert _step_tools(steps, ids, "move", driven) == [
        "move_job",
        "message_guest",
        "request_money_decision",
    ]


def test_a_long_pack_loses_leads_first_and_stays_json():
    pack = {
        "knowledge": [{"text": "k" * 900} for _ in range(20)],
        "precedents": [{"what": "p" * 900} for _ in range(20)],
        "facts": [{"id": i, "value": "f" * 40} for i in range(40)],
        "stay": {"check_in_time": "15:00"},
        "state": {"case": {"id": 1}},
    }
    text = fit_pack(pack, limit=6000)
    got = json.loads(text)
    assert len(text) <= 6000
    assert list(got)[:2] == ["state", "stay"] and got["stay"]["check_in_time"] == "15:00"
    assert got["precedents"] == [] and len(got["facts"]) == 40  # leads go before records
    assert got["trimmed"]["precedents"] == 20 and "knowledge" in got["trimmed"]


async def test_a_guest_message_is_worked_on_its_own_need(app_client, monkeypatch):
    client, services = app_client
    await HANDLERS["weather_watch"](services, await _weather_task(services))
    await drain(services)
    stadtbahn = "rsv-640448e63676"  # arrives on Sunday: the weather check opened its case
    async with services.db.tx() as tx:
        case = await tx.first(tx.select(cases, cases.c.reservation_id == stadtbahn))
        version = await tx.first(tx.select(needs, needs.c.situation_type == "weather_prep"))
        # An older need that is still open, as the weather check leaves one behind when
        # a person has to check the flat.
        await tx.insert(
            needs,
            {
                "case_id": case["id"],
                "summary": "Get the flat ready for the weather",
                "situation_type": "weather_prep",
                "playbook_id": "weather_prep",
                "playbook_version_id": version["playbook_version_id"],
                "step_id": version["step_id"],
                "lane": "constrained",
                "proof": version["proof"],
            },
        )
        await tx.set(cases, case["id"], status="open", mode="agent")
    seen = use_model(
        services, monkeypatch, lambda prompt, tools, n: [ToolCall("message_guest", ANSWER)]
    )
    await guest_says(client, services, stadtbahn, "What time is check-in?")

    playbook = next(
        t.text for t in seen[0]["prompt"].turns if t.text and "Pinned playbook" in t.text
    )
    assert '"id": "guest_question"' in playbook
    assert "set_climate" not in seen[0]["tools"]


async def _weather_task(services):
    from app.db.models import scheduled_tasks

    async with services.db.tx() as tx:
        return await tx.first(
            tx.select(scheduled_tasks, scheduled_tasks.c.handler == "weather_watch")
        )


async def test_the_weather_check_runs_in_code_when_a_model_is_configured(app_client, monkeypatch):
    _, services = app_client

    def never(prompt, tools, n):
        raise AssertionError("the weather plan is code; it must not ask the model")

    seen = use_model(services, monkeypatch, never)
    await HANDLERS["weather_watch"](services, await _weather_task(services))
    await drain(services)
    await settle_scoring()

    from app.db.models import climate_devices

    async with services.db.tx() as tx:
        loft = await tx.get(climate_devices, "clm-kb-loft")
        failed = await tx.count(events, events.c.status == "failed")
        handed = await tx.count(tickets, tickets.c.title == "Take over: turn budget spent")
    assert not seen and not failed and not handed
    assert loft["scheduled"]["mode"] == "heat" and loft["scheduled"]["setpoint_c"] == 21


async def test_outside_news_reaches_each_affected_case_without_failing(app_client):
    client, services = app_client
    r = await client.post(
        "/api/v1/events",
        headers=SERVICE,
        json={
            "kind": "outside_world",
            "text": "The provider's status page shows a fiber outage in 12047 Berlin Neukölln, "
            "expected fix 13:00.",
            "refs": {},
        },
    )
    assert r.status_code in (200, 202), r.text
    await drain(services)
    async with services.db.tx() as tx:
        event = await tx.get(events, r.json()["event_id"])
        fault = await tx.first(tx.select(faults, faults.c.source_ref == f"event:{event['id']}"))
        updates = await tx.all(
            tx.select(events, events.c.kind == "fault_update").order_by(events.c.id)
        )
    # The fault session has no guest: the estimate goes out through each stay's case.
    assert event["status"] == "done", event["error"]
    assert fault["eta_status"] == "claimed"
    mine = [e for e in updates if (e["refs"] or {}).get("fault_id") == fault["id"]]
    assert mine and all(e["status"] == "done" for e in mine)


async def test_a_guest_who_asks_for_a_person_gets_one_after_the_reply(app_client, monkeypatch):
    client, services = app_client
    use_model(
        services, monkeypatch, lambda prompt, tools, n: [ToolCall("finish_turn", {})]
    )  # even a model that says nothing
    case, out, handovers = await guest_says(
        client, services, HANNAH, "I don't want to talk to a bot. Can a real person call me?"
    )
    assert case["mode"] == "person" and "needs_person" in case["flags"]
    assert [h["title"] for h in handovers] == ["Take over: The guest asks for a person"]
    assert any("at the latest" in (m["text"] or "") for m in out)  # told before the hand-over


async def test_one_need_tags_untagged_points_and_the_reply_is_sent(app_client):
    from app.gate import gate
    from app.playbooks import store

    _, services = app_client
    ctx = await ctx_for(services, SARAH)
    async with services.db.tx() as tx:
        version, playbook = await store.active(tx, "guest_question")
        need = await tx.insert(
            needs,
            {
                "case_id": ctx.case_id,
                "summary": "Who looks after the heating?",
                "situation_type": playbook.id,
                "playbook_id": playbook.id,
                "playbook_version_id": version["id"],
                "proof": playbook.proof.model_dump(exclude_none=True),
            },
        )
    args = registry.validate(
        "message_guest", {"brief": {**ANSWER["brief"], "need_ids": [need["id"]]}}
    )
    verdict = await gate.submit(ctx, registry.get("message_guest"), args)
    assert verdict.result["status"] == "sent", verdict.result


def test_band_one_goes_up_to_tier_two_and_money_still_to_three():
    from app.rules.lanes import Lane

    msg = [{"kind": "guest_message"}]
    locked_out = {"situation_type": "something_broken", "flags": ["no_access"]}
    band1 = {"flags": ["no_access"], "rank_band": 1}
    assert pick_tier(msg, band1, locked_out, lane=Lane.CONSTRAINED) == 2
    money = {"flags": ["no_access", "money"], "rank_band": 1}
    assert pick_tier(msg, money, locked_out, lane=Lane.CONSTRAINED) == 3


async def test_a_finding_turn_yields_while_the_guest_message_is_in_flight(app_client):
    from app.agent.session import SessionBusy
    from app.agent.turn import run_turn
    from app.events.envelope import EventIn, internal
    from app.events.queue import enqueue

    _, services = app_client
    ctx = await ctx_for(services, SARAH)
    now = services.now()
    async with services.db.tx() as tx:
        await enqueue(
            tx,
            services,
            EventIn(
                kind="guest_message",
                at=now,
                source="guest",
                refs={"reservationResourceId": SARAH},
                text="I'm locked out, the door code does not work",
                dedupe_key="t:locked-out",
            ),
        )
        fid, _ = await enqueue(
            tx,
            services,
            internal(
                "finding",
                now,
                {"reservation_id": SARAH, "case_id": ctx.case_id},
                "The guest asked about the extension",
                queue="background",
                dedupe="t:finding",
            ),
        )
        finding = await tx.get(events, fid)
        sent_before = await tx.count(
            messages, messages.c.case_id == ctx.case_id, messages.c.direction == "out"
        )
    with pytest.raises(SessionBusy):
        await run_turn(services, ctx.session_id, [finding])
    async with services.db.tx() as tx:
        sent_after = await tx.count(
            messages, messages.c.case_id == ctx.case_id, messages.c.direction == "out"
        )
        notes = await tx.all(
            tx.select(session_messages, session_messages.c.session_id == ctx.session_id)
        )
    assert sent_after == sent_before
    assert any(n["text"] == "yielded: guest wrote" for n in notes)


async def _guest_and_finding(services, ctx, tag: str):
    from app.events.envelope import EventIn, internal
    from app.events.queue import enqueue

    now = services.now()
    async with services.db.tx() as tx:
        await enqueue(
            tx,
            services,
            EventIn(
                kind="guest_message",
                at=now,
                source="guest",
                refs={"reservationResourceId": SARAH},
                text="I'm locked out, the door code does not work",
                dedupe_key=f"{tag}:guest",
            ),
        )
        fid, _ = await enqueue(
            tx,
            services,
            internal(
                "finding",
                now,
                {"reservation_id": SARAH, "case_id": ctx.case_id},
                "The guest asked about the extension",
                queue="background",
                dedupe=f"{tag}:finding",
            ),
        )
        return await tx.get(events, fid)


async def test_a_staged_reply_is_not_sent_when_the_guest_wrote_meanwhile(app_client):
    from app.agent.session import SessionBusy
    from app.agent.turn import _flush_staged_reply
    from app.replies.brief import Brief, TurnReply

    _, services = app_client
    ctx = await ctx_for(services, SARAH)
    ctx.event = await _guest_and_finding(services, ctx, "t:flush")
    reply = TurnReply(reservation_id=SARAH)
    reply.add_brief(Brief(reservation_id=SARAH, kind="answer", **ANSWER["brief"]))
    async with services.db.tx() as tx:
        sent_before = await tx.count(
            messages, messages.c.case_id == ctx.case_id, messages.c.direction == "out"
        )
    with pytest.raises(SessionBusy):
        await _flush_staged_reply(ctx, reply, yield_to_guest=True)
    async with services.db.tx() as tx:
        sent_after = await tx.count(
            messages, messages.c.case_id == ctx.case_id, messages.c.direction == "out"
        )
        notes = await tx.all(
            tx.select(session_messages, session_messages.c.session_id == ctx.session_id)
        )
    assert sent_after == sent_before
    assert any(n["text"] == "yielded: guest wrote; staged reply not sent" for n in notes)


async def test_a_staged_reply_is_staged_again_when_the_turn_is_retried(app_client):
    from app.gate import gate
    from app.replies.brief import TurnReply

    _, services = app_client
    ctx = await ctx_for(services, SARAH)
    args = registry.validate("message_guest", ANSWER)
    ctx.staged_reply = TurnReply(reservation_id=SARAH)
    first = await gate.submit(ctx, registry.get("message_guest"), args)
    assert first.result["status"] == "staged" and ctx.staged_reply.has_content
    ctx.staged_reply = TurnReply(reservation_id=SARAH)  # the retried turn starts empty
    again = await gate.submit(ctx, registry.get("message_guest"), args)
    assert again.result["status"] == "staged"
    assert ctx.staged_reply.has_content  # the call ran again rather than replaying


async def test_a_custom_point_with_only_text_en_is_sent(app_client, monkeypatch):
    client, services = app_client
    only_text = {"brief": {"points": [{"key": "custom", "text_en": "Check-in is from 15:00."}]}}
    use_model(
        services, monkeypatch, lambda prompt, tools, n: [ToolCall("message_guest", only_text)]
    )
    _, out, _ = await guest_says(client, services, HANNAH, "What time is check-in?")
    assert any("15:00" in (m["text"] or "") for m in out)


async def test_an_item_request_left_pending_still_tells_the_guest(app_client, monkeypatch):
    import re

    from app.db.models import reservations
    from app.inventory import service as inv_service

    client, services = app_client
    async with services.db.tx() as tx:
        rsv = await tx.get(reservations, HANNAH)
        found = await inv_service.check_inventory(tx, unit_id=rsv["unit_id"], query="baby cot")
    assert found["match_status"] == "extra_available"
    cot = found["matched_item"]["id"]
    seen = use_model(
        services,
        monkeypatch,
        lambda prompt, tools, n: [ToolCall("request_extra_inventory", {"item_id": cot})],
        situation="inventory_request",
    )
    case, out, handovers = await guest_says(
        client, services, HANNAH, "Could we have a baby cot in the flat?"
    )
    assert len(seen) == 1, "a pending approval ends the turn"
    texts = [m["text"] or "" for m in out]
    assert any("property owner" in t and re.search(r"\b\d{2}:\d{2}\b", t) for t in texts), texts
