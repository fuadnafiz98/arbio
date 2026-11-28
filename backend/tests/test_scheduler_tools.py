"""The agent's scheduling tools and their limits (plan section 21), the session-facing
handlers (``wake_session``, ``agent_check``), ``fault_impacts`` and the overdue rule."""

from datetime import datetime, timedelta

import pytest

from app.agent.session import ensure
from app.cases.service import ensure_case
from app.db.models import cases, events, findings, impacts, scheduled_tasks
from app.scheduler import loop
from app.scheduler.handlers import HANDLERS, end_tasks_for
from app.tools.registry import ToolCtx, ToolError, registry

pytestmark = pytest.mark.anyio
DANIEL = "rsv-198d6c3f0eda"
SARAH = "rsv-03585cf0370c"


async def _ctx(services, reservation_id: str) -> ToolCtx:
    async with services.db.tx() as tx:
        case, _ = await ensure_case(tx, services, reservation_id=reservation_id)
        session = await ensure(tx, "case", case["id"])
    return ToolCtx(services=services, session=session, case=case)


async def _call(services, ctx: ToolCtx, name: str, **raw) -> dict:
    tool = registry.get(name)
    args = registry.validate(name, raw)
    async with services.db.tx() as tx:
        return await tool.run(ctx, tx, args)


async def _seeded(services, name: str):
    async with services.db.tx() as tx:
        return await tx.first(tx.select(scheduled_tasks, scheduled_tasks.c.name == name))


async def test_tools_are_registered(app_client):
    for name in ("schedule_task", "reschedule_next_run", "cancel_task"):
        assert registry.get(name).group == "scheduling"
        assert registry.get(name).kind == "change"


async def test_interval_under_five_minutes_is_rejected(app_client):
    _, services = app_client
    ctx = await _ctx(services, DANIEL)
    with pytest.raises(ToolError, match="five minutes"):
        await _call(
            services,
            ctx,
            "schedule_task",
            handler="wake_session",
            schedule_kind="interval",
            schedule_value="4m",
            reason="poll the lock",
        )
    with pytest.raises(ToolError, match="five minutes"):
        await _call(
            services,
            ctx,
            "schedule_task",
            handler="wake_session",
            schedule_kind="cron",
            schedule_value="*/2 * * * *",
            reason="poll",
        )
    with pytest.raises(ToolError):
        registry.validate(
            "schedule_task",
            {"handler": "lock_health", "schedule_value": "11:00", "reason": "sneaky"},
        )
    out = await _call(
        services,
        ctx,
        "schedule_task",
        handler="wake_session",
        schedule_kind="interval",
        schedule_value="5m",
        reason="poll the lock",
    )
    task = out["task"]
    assert task["case_id"] == ctx.case_id and not task["protected"]
    assert task["effective_next_run_at"] == "2026-11-28T10:05:00+01:00"
    row = await _seeded(services, task["name"])
    assert row["created_by"] == "agent" and row["reason"] == "poll the lock"
    assert row["params"]["session_id"] == ctx.session_id
    assert row["expires_at"] is None


async def test_eleventh_open_task_is_rejected(app_client):
    _, services = app_client
    ctx = await _ctx(services, DANIEL)
    for i in range(10):
        await _call(
            services,
            ctx,
            "schedule_task",
            handler="wake_session",
            schedule_value=f"2026-11-28T{11 + i}:00:00+01:00",
            note=f"check {i}",
            reason="follow up",
        )
    with pytest.raises(ToolError, match="ten open tasks"):
        await _call(
            services,
            ctx,
            "schedule_task",
            handler="wake_session",
            schedule_value="2026-11-28T22:00:00+01:00",
            reason="one more",
        )
    # Another case has its own allowance.
    other = await _ctx(services, SARAH)
    await _call(
        services,
        other,
        "schedule_task",
        handler="wake_session",
        schedule_value="22:00",
        reason="follow up",
    )
    # A cancelled task no longer counts.
    async with services.db.tx() as tx:
        mine = await tx.first(tx.select(scheduled_tasks, scheduled_tasks.c.case_id == ctx.case_id))
    await _call(services, ctx, "cancel_task", task=mine["id"], reason="not needed")
    await _call(
        services,
        ctx,
        "schedule_task",
        handler="wake_session",
        schedule_value="2026-11-28T22:00:00+01:00",
        reason="one more",
    )


async def test_protected_check_only_comes_earlier(app_client):
    _, services = app_client
    ctx = await _ctx(services, DANIEL)
    with pytest.raises(ToolError, match="only come earlier"):
        await _call(
            services,
            ctx,
            "reschedule_next_run",
            task="lock_health",
            at="13:00",
            reason="later is fine",
        )
    with pytest.raises(ToolError, match="only come earlier"):
        await _call(
            services,
            ctx,
            "reschedule_next_run",
            task="lock_health",
            at="2026-11-28T12:00:00+01:00",
            reason="same time",
        )
    with pytest.raises(ToolError, match="cannot be cancelled"):
        await _call(services, ctx, "cancel_task", task="lock_health", reason="silence it")

    out = await _call(
        services,
        ctx,
        "reschedule_next_run",
        task="lock_health",
        at="11:15",
        reason="confirm the battery change",
    )
    assert out["task"]["effective_next_run_at"] == "2026-11-28T11:15:00+01:00"
    row = await _seeded(services, "lock_health")
    assert row["override_reason"] == "confirm the battery change"
    assert row["enabled"] and row["next_run_at"].isoformat() == "2026-11-28T11:00:00+00:00"
    # Once moved earlier, it cannot be pushed back to 11:30 either.
    with pytest.raises(ToolError, match="only come earlier"):
        await _call(
            services, ctx, "reschedule_next_run", task=row["id"], at="11:30", reason="later"
        )


async def test_own_tasks_move_anywhere_and_others_are_off_limits(app_client):
    _, services = app_client
    ctx = await _ctx(services, DANIEL)
    other = await _ctx(services, SARAH)
    out = await _call(
        services,
        ctx,
        "schedule_task",
        handler="wake_session",
        schedule_value="11:00",
        note="did Sophie accept?",
        reason="answer by",
    )
    tid = out["task"]["id"]
    moved = await _call(
        services,
        ctx,
        "reschedule_next_run",
        task=tid,
        at="18:00",
        reason="Sophie asked for more time",
    )
    assert moved["task"]["effective_next_run_at"] == "2026-11-28T18:00:00+01:00"
    with pytest.raises(ToolError):
        await _call(services, other, "reschedule_next_run", task=tid, at="12:00", reason="mine")
    with pytest.raises(ToolError):
        await _call(services, other, "cancel_task", task=tid, reason="not mine")
    done = await _call(services, ctx, "cancel_task", task=tid, reason="Sophie accepted")
    assert done["task"]["enabled"] is False
    assert (await _seeded(services, out["task"]["name"]))["reason"] == "Sophie accepted"


async def test_wake_session_emits_one_timer_per_run(app_client):
    _, services = app_client
    ctx = await _ctx(services, DANIEL)
    out = await _call(
        services,
        ctx,
        "schedule_task",
        handler="wake_session",
        schedule_value="10:30",
        note="did Sophie accept?",
        reason="answer by",
    )
    services.clock.set(datetime.fromisoformat("2026-11-28T10:30:00+01:00"))
    ran = [r for r in await loop.tick(services) if r["task"] == out["task"]["name"]]
    assert ran == [{"task": out["task"]["name"], "outcome": "nothing", "events": 1, "findings": 0}]
    async with services.db.tx() as tx:
        (timer,) = await tx.all(tx.select(events, events.c.kind == "timer"))
        task = await tx.get(scheduled_tasks, out["task"]["id"])
    assert timer["refs"] == {
        "session_id": ctx.session_id,
        "case_id": ctx.case_id,
        "fault_id": None,
        "note": "did Sophie accept?",
        "task_id": task["id"],
    }
    assert timer["dedupe_key"] == f"task:{task['id']}:0"
    assert task["enabled"] is False  # a one-off task is done after its run

    # Tasks end with their case.
    again = await _call(
        services,
        ctx,
        "schedule_task",
        handler="wake_session",
        schedule_kind="interval",
        schedule_value="30m",
        reason="keep watch",
    )
    async with services.db.tx() as tx:
        assert await end_tasks_for(tx, case_id=ctx.case_id, reason="case closed") == 1
        row = await tx.get(scheduled_tasks, again["task"]["id"])
    assert row["enabled"] is False and row["reason"] == "case closed"


async def test_agent_check_without_a_model_is_skipped(app_client):
    _, services = app_client
    ctx = await _ctx(services, DANIEL)
    out = await _call(
        services,
        ctx,
        "schedule_task",
        handler="agent_check",
        schedule_value="10:30",
        instruction="Has Daniel written since 22:00?",
        reason="watch the late arrival",
    )
    task = await _seeded(services, out["task"]["name"])
    result = await HANDLERS["agent_check"](services, task)
    assert result == {"events": 0, "findings": 0, "skipped": "no model"}


async def test_fault_impacts_adds_new_stays_once(app_client):
    _, services = app_client
    from app.faults.service import open_fault

    async with services.db.tx() as tx:
        fault, _ = await open_fault(
            tx,
            services,
            kind="planned_work",
            scope="building",
            scope_id="bld-c4dd6b9eba2c",
            symptom="No heating and no hot water in the front building",
            effective_from=datetime.fromisoformat("2026-11-28T08:00:00+01:00"),
            effective_to=datetime.fromisoformat("2026-11-28T16:00:00+01:00"),
            owner_team="property_management_de",
        )
    task = await _seeded(services, "fault_impacts")
    first = await HANDLERS["fault_impacts"](services, task)
    assert first == {"events": 2, "findings": 2}
    async with services.db.tx() as tx:
        rows = await tx.all(tx.select(impacts, impacts.c.fault_id == fault["id"]))
        updates = await tx.all(tx.select(events, events.c.kind == "fault_update"))
        found = await tx.all(tx.select(findings, findings.c.check == "fault_impacts"))
    assert {r["reservation_id"] for r in rows} == {DANIEL, SARAH}
    assert all(r["state"] == "possible" and r["case_id"] for r in rows)
    assert sorted(u["refs"]["case_id"] for u in updates) == sorted(r["case_id"] for r in rows)
    assert all(f["fault_id"] == fault["id"] for f in found)
    assert await HANDLERS["fault_impacts"](services, task) == {"events": 0, "findings": 0}


async def test_second_missed_deadline_marks_the_case_overdue(app_client):
    _, services = app_client
    henrik = "rsv-c3c3c18f9dec"
    async with services.db.tx() as tx:
        case, _ = await ensure_case(tx, services, reservation_id=henrik)
    task = await _seeded(services, "unanswered")
    await HANDLERS["unanswered"](services, task)
    async with services.db.tx() as tx:
        row = await tx.get(cases, case["id"])
        (finding,) = await tx.all(
            tx.select(findings, findings.c.check == "unanswered", findings.c.case_id == case["id"])
        )
    assert (row["missed_deadlines"], row["overdue"]) == (1, False)
    assert finding["affected_stays"] == [henrik]

    # Same moment again: the woken session has had no time to reply yet.
    await HANDLERS["unanswered"](services, task)
    async with services.db.tx() as tx:
        assert not (await tx.get(cases, case["id"]))["overdue"]

    # A whole reply window later, still nothing: the second miss.
    services.clock.set(services.now() + timedelta(minutes=11))
    out = await HANDLERS["unanswered"](services, task)
    assert out["overdue"] >= 1
    async with services.db.tx() as tx:
        row = await tx.get(cases, case["id"])
        assert await tx.count(findings, findings.c.case_id == case["id"]) == 1
    assert (row["missed_deadlines"], row["overdue"]) == (2, True)


async def test_a_reply_or_person_mode_stops_the_unanswered_check(app_client):
    _, services = app_client
    from app.messages.store import conversation_for, send_outbound

    async with services.db.tx() as tx:
        conv = await conversation_for(tx, reservation_id="rsv-7cb7747f20b4")
        await send_outbound(
            tx,
            services,
            conversation=conv,
            text="Of course, enjoy the dinner.",
            sender_type="agent",
            sender_name="Arbio",
            source="engine",
            at=services.now(),
            idem_key="t:rhys",
        )
        carlos, _ = await ensure_case(tx, services, reservation_id="rsv-7d4f21c4d58c")
        await tx.set(cases, carlos["id"], mode="person")
    await HANDLERS["unanswered"](services, await _seeded(services, "unanswered"))
    async with services.db.tx() as tx:
        stays = {
            f["affected_stays"][0]
            for f in await tx.all(tx.select(findings, findings.c.check == "unanswered"))
        }
    assert "rsv-7cb7747f20b4" not in stays and "rsv-7d4f21c4d58c" not in stays
    assert len(stays) == 11
