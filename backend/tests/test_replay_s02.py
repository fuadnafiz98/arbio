"""S02, both branches (plan section 28).

Prevented: the startup sweep opens a battery job and a fact check for the key box code,
both offered to Arbio Field Ops Berlin. Once the job is proven and the code confirmed,
Daniel's arrival produces a "door opened" event, his case has no lockout need, and
nobody wrote to him about the lock.

Job declined: no code is sent before Daniel is verified; with the key box code still
conflicting no code is sent at all, the on-call person is dispatched, Daniel is told a
time, and the case is in person mode. The need never closes on a message being sent.
"""

import re

import pytest

from app.db.models import (
    OPEN_TICKET_STATUSES,
    cases,
    conversations,
    events,
    facts,
    messages,
    needs,
    sim_state,
    tickets,
    vendors,
)
from app.replay import sim
from tests.conftest import at, start_replay, stop_replay

DANIEL = "rsv-198d6c3f0eda"
STUDIO = "unt-04d1cfc2733a"


@pytest.fixture(scope="module")
def anyio_backend():
    return "asyncio"


pytestmark = pytest.mark.anyio


async def to_daniel(services):
    async with services.db.tx() as tx:
        conv = [
            c["id"]
            for c in await tx.all(
                tx.select(conversations, conversations.c.reservation_id == DANIEL)
            )
        ]
        return await tx.all(
            tx.select(
                messages,
                messages.c.conversation_id.in_(conv),
                messages.c.direction == "out",
                messages.c.source != "pack",
                messages.c.category != "checkin_guide",
            ).order_by(messages.c.at)
        )


class TestPrevented:
    @pytest.fixture(scope="class")
    async def replay(self, module_env):
        ctx, client, services = await start_replay()
        yield client, services
        await stop_replay(ctx, client)

    async def test_sweep_offers_both_jobs_to_field_ops_berlin(self, replay):
        _, services = replay
        async with services.db.tx() as tx:
            fo = await tx.first(tx.select(vendors, vendors.c.name == "Arbio Field Ops Berlin"))
            jobs = await tx.all(
                tx.select(
                    tickets,
                    tickets.c.unit_id == STUDIO,
                    tickets.c.source == "engine",
                    tickets.c.type == "job",
                )
            )
        battery = [j for j in jobs if j["proof_type"] == "device_reading"]
        check = [j for j in jobs if j["proof_type"] == "reading"]
        assert battery and check
        for j in battery + check:
            assert j["owner_type"] == "vendor" and j["owner_ref"] == str(fo["id"])
            assert j["vendor_reason"]
            assert j["status"] == "offered"
        assert battery[0]["planned_at"] < at("2026-11-28T22:30:00+01:00")

    async def test_daniel_walks_in(self, replay):
        _, services = replay
        await sim.advance(services, to=at("2026-11-28T23:55:00+01:00"))
        async with services.db.tx() as tx:
            jobs = await tx.all(
                tx.select(
                    tickets,
                    tickets.c.unit_id == STUDIO,
                    tickets.c.source == "engine",
                    tickets.c.type == "job",
                )
            )
            key = await tx.first(
                tx.select(facts, facts.c.subject == STUDIO, facts.c.attribute == "backup_key_code")
            )
            opened = await tx.all(
                tx.select(
                    events,
                    events.c.kind == "device_event",
                    events.c.dedupe_key == "world:S02:door_opened",
                )
            )
            withheld = (await tx.get(sim_state, tx.org))["withheld"]
            case = await tx.first(tx.select(cases, cases.c.reservation_id == DANIEL))
            lockout = (
                await tx.all(
                    tx.select(
                        needs,
                        needs.c.case_id == case["id"],
                        needs.c.situation_type == "cannot_get_in",
                    )
                )
                if case
                else []
            )
        assert any(j["proof_type"] == "device_reading" and j["status"] == "proven" for j in jobs)
        assert key["status"] == "confirmed"
        assert opened
        keys = {w["key"] for w in withheld}
        assert {"S02:1", "S02:5", "S02:6"} <= keys
        assert lockout == []
        assert not any(
            re.search(r"lock|door|key ?box|keypad|battery", m["text"], re.I)
            for m in await to_daniel(services)
        )


class TestJobDeclined:
    @pytest.fixture(scope="class")
    async def replay(self, module_env):
        ctx, client, services = await start_replay(branch={"S02": "job_declined"})
        yield client, services
        await stop_replay(ctx, client)

    async def test_lockout_goes_to_a_person_without_a_code(self, replay):
        _, services = replay
        await sim.advance(services, to=at("2026-11-28T23:49:00+01:00"))
        async with services.db.tx() as tx:
            key = await tx.first(
                tx.select(facts, facts.c.subject == STUDIO, facts.c.attribute == "backup_key_code")
            )
            case = await tx.first(tx.select(cases, cases.c.reservation_id == DANIEL))
            need = await tx.first(
                tx.select(
                    needs, needs.c.case_id == case["id"], needs.c.situation_type == "cannot_get_in"
                )
            )
            dispatched = await tx.all(
                tx.select(
                    tickets,
                    tickets.c.case_id == case["id"],
                    tickets.c.status.in_(OPEN_TICKET_STATUSES + ("declined",)),
                )
            )
        assert key["status"] == "conflicting"
        assert need is not None and need["status"] == "open"
        sent = [m for m in await to_daniel(services) if m["at"] >= at("2026-11-28T23:47:00+01:00")]
        assert sent, "Daniel was not answered"
        assert sent[0]["at"] <= at("2026-11-28T23:49:00+01:00")  # critical: two minutes
        assert not any("{{cred:" in m["text"] for m in await to_daniel(services))
        assert re.search(r"\d{2}:\d{2}", sent[0]["text"])  # told a time
        assert dispatched
        assert case["mode"] == "person"
