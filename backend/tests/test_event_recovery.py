import asyncio
from contextlib import suppress
from dataclasses import replace

import pytest
import sqlalchemy as sa

from app.agent import turn
from app.agent.summarise import maybe_summarise
from app.db.models import agent_sessions, events
from app.db.seed import seed_database
from app.db.session import Database
from app.events.worker import process_one
from app.replay import pack_loader, sim
from tests.conftest import actor

pytestmark = pytest.mark.anyio
RESERVATION = "rsv-42e3c5922f83"


async def _enqueue_message(client) -> int:
    response = await client.post(
        "/api/v1/guest/messages",
        headers=actor("guest", "reset-test", reservation_ids=[RESERVATION]),
        json={"text": "What time is checkout?"},
    )
    assert response.status_code == 202
    return response.json()["event_id"]


@pytest.mark.parametrize("reset_identities", [False, True])
async def test_pack_reload_waits_for_active_turn(app_client, monkeypatch, reset_identities):
    client, services = app_client
    await _enqueue_message(client)
    entered = asyncio.Event()
    finish = asyncio.Event()
    clearing = asyncio.Event()
    actual_clear = pack_loader.clear

    async def hold_turn(svc, session_id, batch, **kwargs):
        entered.set()
        await finish.wait()
        async with svc.db.tx() as tx:
            assert await tx.get(agent_sessions, session_id) is not None

    async def observe_clear(tx, *, pack_too):
        clearing.set()
        await actual_clear(tx, pack_too=pack_too)

    async def reload():
        if reset_identities:
            return await seed_database(other_services, reset_identities=True)
        return await sim.load(other_services, sweep=False)

    monkeypatch.setattr(turn, "run_turn", hold_turn)
    monkeypatch.setattr(pack_loader, "clear", observe_clear)
    other_services = replace(services, db=Database(services.db.engine, services.db.org))
    worker = asyncio.create_task(process_one(services))
    reset = None
    try:
        await asyncio.wait_for(entered.wait(), timeout=5)
        reset = asyncio.create_task(reload())
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(clearing.wait(), timeout=0.5)
    finally:
        try:
            finish.set()
            assert await asyncio.wait_for(worker, timeout=5)
            if reset is not None:
                await asyncio.wait_for(reset, timeout=15)
        finally:
            await other_services.db.close_activity()
    assert clearing.is_set()


async def test_worker_cancellation_requeues_claimed_event(app_client, monkeypatch):
    client, services = app_client
    event_id = await _enqueue_message(client)
    entered = asyncio.Event()

    async def hold_turn(*args, **kwargs):
        entered.set()
        await asyncio.Future()

    monkeypatch.setattr(turn, "run_turn", hold_turn)
    worker = asyncio.create_task(process_one(services))
    try:
        await asyncio.wait_for(entered.wait(), timeout=5)
    finally:
        worker.cancel()
        with suppress(asyncio.CancelledError):
            await worker
    async with services.db.tx() as tx:
        row = await tx.get(events, event_id)
    assert row["status"] == "queued"
    assert row["processed_at"] is None

    async def finish_turn(*args, **kwargs):
        return None

    monkeypatch.setattr(turn, "run_turn", finish_turn)
    assert await process_one(services)
    async with services.db.tx() as tx:
        assert (await tx.get(events, event_id))["status"] == "done"


async def test_seed_retries_when_a_reader_holds_a_table_lock(app_client):
    _, services = app_client
    async with services.db.tx() as reader:
        await reader.execute(sa.text("SELECT 1 FROM cases LIMIT 1"))
        reset = asyncio.create_task(seed_database(services, reset_identities=True))
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(asyncio.shield(reset), timeout=0.25)
    result = await asyncio.wait_for(reset, timeout=15)
    assert result["seed_counts"]["cases"] > 0


async def test_missing_session_skips_summary(app_client):
    _, services = app_client
    await maybe_summarise(services, 0)


async def test_background_work_on_a_stay_waits_for_its_guest_message(app_client):
    from datetime import timedelta

    from app.events.envelope import EventIn, internal
    from app.events.queue import claim_next, enqueue

    _, services = app_client
    now = services.now()
    async with services.db.tx() as tx:
        guest, _ = await enqueue(
            tx,
            services,
            EventIn(
                kind="guest_message",
                at=now,
                source="guest",
                refs={"reservationResourceId": RESERVATION},
                text="I am locked out",
                dedupe_key="t:guest-first",
            ),
        )
        # Older than anything else, so it is the next background event once it may run.
        finding, _ = await enqueue(
            tx,
            services,
            internal(
                "finding",
                now - timedelta(days=3650),
                {"reservation_id": RESERVATION},
                "unanswered",
                queue="background",
                dedupe="t:finding-after",
            ),
        )
    async with services.db.tx() as tx:
        first = await claim_next(tx, now, queue="background")
        assert first is None or first["id"] != finding
        if first is not None:
            await tx.set(events, first["id"], status="queued")
    async with services.db.tx() as tx:
        await tx.set(events, guest, status="done")
    async with services.db.tx() as tx:
        got = await claim_next(tx, now, queue="background")
    assert got is not None and got["id"] == finding
