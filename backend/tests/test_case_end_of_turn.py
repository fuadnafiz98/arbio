from datetime import timedelta

import pytest

from app.agent.rules import end_of_turn
from app.agent.turn import Budget
from app.db.models import agent_sessions, cases, needs, promises, scheduled_tasks, tickets
from app.playbooks import store
from app.tickets.service import create
from tests.test_engine import SARAH, ctx_for

pytestmark = pytest.mark.anyio


@pytest.mark.parametrize("condition", ["budget", "stuck", "promise", "staff_ticket"])
async def test_case_closure_precedes_turn_escalation(app_client, condition):
    _, services = app_client
    ctx = await ctx_for(services, SARAH)
    now = services.now()
    async with services.db.tx() as tx:
        await tx.set(
            cases,
            ctx.case_id,
            last_guest_message_at=now,
            last_reply_at=now,
            next_update_due_at=now + timedelta(minutes=15),
        )
        version, playbook = await store.active(tx, "something_broken")
        need = await tx.insert(
            needs,
            {
                "case_id": ctx.case_id,
                "summary": "The tap no longer leaks",
                "situation_type": playbook.id,
                "playbook_id": playbook.id,
                "playbook_version_id": version["id"],
                "proof": playbook.proof.model_dump(exclude_none=True),
                "proof_seen": ["guest_confirms"],
            },
        )
        job, _ = await create(
            tx,
            services,
            type="job",
            title="Repair the leaking tap",
            owner_type="vendor",
            owner_ref="1",
            case_id=ctx.case_id,
            need_id=need["id"],
            proof_type="photo",
            status="proven",
        )
        await tx.set(tickets, job["id"], proof=[{"kind": "photo", "url": "test:tap"}])
        if condition == "stuck":
            await tx.set(agent_sessions, ctx.session_id, stuck_count=3)
        if condition == "promise":
            await tx.insert(
                promises,
                {
                    "case_id": ctx.case_id,
                    "to_whom": "guest",
                    "text": "Send the technician’s written report.",
                    "made_by": "staff",
                },
            )
        if condition == "staff_ticket":
            await create(
                tx,
                services,
                type="handover",
                title="Review technician report with the guest",
                owner_type="team",
                owner_ref="guest_comm_de_at",
                case_id=ctx.case_id,
                goal_key=f"handover:case:{ctx.case_id}",
            )

    budget = Budget() if condition == "stuck" else Budget(seconds=0)
    await end_of_turn(ctx, budget, changed=False)

    async with services.db.tx() as tx:
        case = await tx.get(cases, ctx.case_id)
        updated_need = await tx.get(needs, need["id"])
        assert updated_need["status"] == "met"
        assert {"vendor_done_proven", "guest_confirms"} <= set(updated_need["proof_seen"])
        handovers = await tx.all(
            tx.select(tickets, tickets.c.case_id == ctx.case_id, tickets.c.type == "handover")
        )
        if condition in ("promise", "staff_ticket"):
            assert case["status"] == "open" and case["mode"] == "person"
            assert len(handovers) == 1
            if condition == "staff_ticket":
                assert handovers[0]["title"] == "Review technician report with the guest"
        else:
            assert case["status"] == "closed" and case["mode"] == "agent"
            assert not handovers
            assert not await tx.count(
                scheduled_tasks, scheduled_tasks.c.case_id == ctx.case_id, scheduled_tasks.c.enabled
            )


@pytest.mark.parametrize("mode", ["agent", "person"])
async def test_a_held_reply_after_a_receipt_sends_one_holding_message(app_client, mode):
    from app.db.models import messages
    from app.messages.acknowledgment import ACKNOWLEDGMENT

    _, services = app_client
    ctx = await ctx_for(services, SARAH)
    now = services.now()
    async with services.db.tx() as tx:
        await tx.set(cases, ctx.case_id, last_guest_message_at=now, last_reply_at=None, mode=mode)
        ctx.case = await tx.get(cases, ctx.case_id)
    ctx.mode = "agent" if mode == "agent" else "assist"
    ctx.intake_acknowledged = True
    ctx.reply_held = True

    await end_of_turn(ctx, Budget(), changed=False)

    async with services.db.tx() as tx:
        out = await tx.all(
            tx.select(
                messages,
                messages.c.case_id == ctx.case_id,
                messages.c.direction == "out",
                messages.c.category.is_distinct_from(ACKNOWLEDGMENT),
            )
        )
    assert len(out) == (1 if mode == "agent" else 0)
    if out:
        assert "at the latest" in out[0]["text"]
