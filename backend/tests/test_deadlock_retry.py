"""Run the planner and turn ranking through a PostgreSQL deadlock."""

import asyncio
from contextlib import asynccontextmanager

import pytest
import sqlalchemy as sa

from app.agent import turn
from app.cases.service import ensure_case
from app.db.models import events, planning_runs, session_messages, ticket_updates
from app.events.envelope import internal
from app.events.queue import enqueue
from app.events.worker import process_one
from app.faults.service import open_fault
from app.planning import service as planning

pytestmark = pytest.mark.anyio
LOFT = "unt-01c572fed84c"
DEPARTING_STAY = "rsv-844fbcc19919"


@asynccontextmanager
async def deadlock_first_write(services):
    """Hold two database locks in opposite order and let the first waiter lose."""
    other_transaction = None

    async def lock(tx, key):
        await tx.execute(sa.select(sa.func.pg_advisory_xact_lock(key)))

    async def collide(tx):
        nonlocal other_transaction
        if other_transaction is not None:
            return
        waiter = await tx.scalar(sa.select(sa.func.pg_backend_pid()))
        other_has_lock = asyncio.Event()

        async def lock_in_reverse():
            async with services.db.tx() as other:
                await lock(other, 25022002)
                other_has_lock.set()
                waiting = sa.text(
                    "SELECT EXISTS (SELECT 1 FROM pg_locks WHERE pid = :pid AND NOT granted)"
                ).bindparams(pid=waiter)
                async with asyncio.timeout(5):
                    while not await other.scalar(waiting):  # noqa: ASYNC110 - PostgreSQL lock state
                        await asyncio.sleep(0.01)
                await lock(other, 25022001)

        await lock(tx, 25022001)
        other_transaction = asyncio.create_task(lock_in_reverse())
        await asyncio.wait_for(other_has_lock.wait(), timeout=5)
        await lock(tx, 25022002)
        pytest.fail("The event transaction should be the deadlock victim")

    try:
        yield collide
    finally:
        if other_transaction is not None:
            await asyncio.wait_for(other_transaction, timeout=5)


async def test_planning_event_commits_one_run_after_deadlock(app_client, monkeypatch):
    _, services = app_client
    async with services.db.tx() as tx:
        await planning.request_replan(tx, services, [LOFT], "concurrent_changes", key="deadlock")
        event = await tx.first(tx.select(events, events.c.dedupe_key == "planning:deadlock"))

    original_write = planning._write_plan
    writes = 0
    async with deadlock_first_write(services) as collide:

        async def write_plan(tx, *args):
            nonlocal writes
            writes += 1
            await original_write(tx, *args)
            await collide(tx)

        monkeypatch.setattr(planning, "_write_plan", write_plan)
        assert await process_one(services, queue="background")

    assert writes == 2
    async with services.db.tx() as tx:
        finished = await tx.get(events, event["id"])
        assert finished["status"] == "done" and finished["error"] is None
        runs = await tx.all(
            tx.select(planning_runs, planning_runs.c.request_key == f"event:{event['id']}")
        )
        assert len(runs) == 1 and runs[0]["status"] == "applied"
        offers = await tx.scalars(
            tx.select_cols(ticket_updates, ticket_updates.c.ticket_id).where(
                ticket_updates.c.body["outcome"].astext == "assignment_offered"
            )
        )
        assert offers and len(offers) == len(set(offers))


async def test_fault_update_ranks_again_without_appending_the_event_twice(app_client, monkeypatch):
    _, services = app_client
    async with services.db.tx() as tx:
        case, _ = await ensure_case(tx, services, reservation_id=DEPARTING_STAY)
        fault, _ = await open_fault(
            tx,
            services,
            kind="asset_fault",
            scope="unit",
            scope_id=LOFT,
            family="outside",
            symptom="Water supply interruption",
        )
        event_id, _ = await enqueue(
            tx,
            services,
            internal(
                "fault_update",
                services.now(),
                {"case_id": case["id"], "fault_id": fault["id"]},
                "Water supply interruption",
                dedupe="fault-deadlock",
            ),
        )

    original_rank = turn.rank_linked
    rankings = 0
    async with deadlock_first_write(services) as collide:

        async def rank_linked(tx, *args, **kwargs):
            nonlocal rankings
            rankings += 1
            await original_rank(tx, *args, **kwargs)
            await collide(tx)

        monkeypatch.setattr(turn, "rank_linked", rank_linked)
        assert await process_one(services, queue="live")

    assert rankings == 2
    async with services.db.tx() as tx:
        finished = await tx.get(events, event_id)
        assert finished["status"] == "done" and finished["error"] is None
        assert (
            await tx.count(
                session_messages,
                session_messages.c.event_id == event_id,
                session_messages.c.role == "event",
            )
            == 1
        )
