"""S06, two families and one flat (plan section 2, stretch): one joint decision for two cases.

The Hoffmanns want to stay until 13:00; the Bergers, with a child and a dog, want to
come in early. Both depend on the same clean, so one decision names both cases and
wakes both sessions when it is made. Each family is told what it means for them.
"""

import pytest
from sqlalchemy.dialects.postgresql import Range

from app.db.models import (
    cases,
    conversations,
    decisions,
    messages,
    pending_calls,
    planning_work,
    reservations,
    tickets,
    vendor_time_off,
)
from app.events.worker import drain
from tests.conftest import ADMIN_GC, at, start_replay, stop_replay

HOFFMANN = "rsv-20f03ee86992"
BERGER = "rsv-a461f8854adb"


@pytest.fixture(scope="module")
def anyio_backend():
    return "asyncio"


@pytest.fixture(scope="module")
async def replay(module_env):
    ctx, client, services = await start_replay()
    yield client, services
    await stop_replay(ctx, client)


pytestmark = pytest.mark.anyio


async def to(services, rid):
    async with services.db.tx() as tx:
        conv = [
            c["id"]
            for c in await tx.all(tx.select(conversations, conversations.c.reservation_id == rid))
        ]
        return await tx.all(
            tx.select(
                messages,
                messages.c.conversation_id.in_(conv),
                messages.c.direction == "out",
                messages.c.source != "pack",
                messages.c.category != "checkin_guide",
            ).order_by(messages.c.id)
        )


async def test_one_decision_names_both_cases_and_wakes_both(replay):
    client, services = replay
    async with services.db.tx() as tx:
        h = await tx.first(tx.select(cases, cases.c.reservation_id == HOFFMANN))
        b = await tx.first(tx.select(cases, cases.c.reservation_id == BERGER))
        joint = await tx.first(
            tx.select(
                tickets,
                tickets.c.type == "decision",
                tickets.c.status == "open",
                tickets.c.case_ids.contains([h["id"], b["id"]]),
            )
        )
    assert joint is not None and joint["owner_ref"] == "guest_comm_de_at"
    assert {o["id"] for o in joint["decision"]["options"]} >= {"late", "shorter", "keep"}
    async with services.db.tx() as tx:
        waiting = await tx.all(tx.select(pending_calls, pending_calls.c.ref_id == joint["id"]))
    assert len({w["session_id"] for w in waiting}) == 2

    before_h, before_b = len(await to(services, HOFFMANN)), len(await to(services, BERGER))
    r = await client.post(
        f"/api/v1/tickets/{joint['id']}/decide", json={"option_id": "shorter"}, headers=ADMIN_GC
    )
    assert r.status_code == 200, r.text
    assert len(r.json()["resumes_session_ids"]) == 2
    await drain(services)
    async with services.db.tx() as tx:
        clean = await tx.first(
            tx.select(tickets, tickets.c.goal_key == f"reservation:{HOFFMANN}:departure_clean")
        )
        work = await tx.get(planning_work, clean["id"])
        departure = await tx.get(reservations, HOFFMANN)
    assert clean["planned_at"] == at("2026-11-28T12:00:00+01:00")
    assert work["reserved_period"].lower == clean["planned_at"]
    assert departure["check_out_time"] == "12:00"
    hoffmann = (await to(services, HOFFMANN))[before_h:]
    berger = (await to(services, BERGER))[before_b:]
    assert hoffmann and "12:00" in hoffmann[-1]["text"]
    assert berger and "15:00" in berger[-1]["text"]  # 12:00 plus the three-hour clean

    async with services.db.tx() as tx:
        move = await tx.first(
            tx.select(decisions, decisions.c.tool == "move_job", decisions.c.verdict == "done")
        )
        absence = await tx.insert(
            vendor_time_off,
            {
                "vendor_id": int(clean["owner_ref"]),
                "worker_id": clean["worker_id"],
                "period": Range(at("2026-11-28T11:00:00+01:00"), at("2026-11-28T11:45:00+01:00")),
                "reason": "The assigned worker is unavailable in the original slot",
            },
        )

    undo_path = f"/api/v1/decisions/{move['id']}/undo"
    denied = await client.post(
        undo_path, json={"reason": "Restore the original time"}, headers=ADMIN_GC
    )
    assert denied.status_code == 409 and denied.json()["error"]["code"] == "assignment_changed"
    async with services.db.tx() as tx:
        assert (await tx.get(tickets, clean["id"]))["planned_at"] == clean["planned_at"]
        assert (await tx.get(reservations, HOFFMANN))["check_out_time"] == "12:00"
        await tx.execute(tx.delete(vendor_time_off, vendor_time_off.c.id == absence["id"]))

    undone = await client.post(
        undo_path, json={"reason": "Restore the original time"}, headers=ADMIN_GC
    )
    assert undone.status_code == 200, undone.text
    await drain(services)
    async with services.db.tx() as tx:
        original = await tx.get(tickets, clean["id"])
        restored_work = await tx.get(planning_work, clean["id"])
        restored_departure = await tx.get(reservations, HOFFMANN)
    assert original["planned_at"] == at("2026-11-28T11:00:00+01:00")
    assert restored_work["reserved_period"].lower == original["planned_at"]
    assert restored_departure["check_out_time"] == "10:00"
