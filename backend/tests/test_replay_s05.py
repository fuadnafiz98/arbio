"""S05, the 15:30 to 16:30 messages (plan section 28).

Carlos's 15:30 message gets a reply within the first-reply deadline, and his 15:48
message gets its own reply with the truth about the washing machine. Tickets exist for
at least three owners, with no second repair job for the washing machine. No two
messages to Carlos say the same thing. His 16:30 message leads to a laundromat look-up
stored as a claimed fact with its URL.
"""

import pytest

from app.db.models import (
    OPEN_TICKET_STATUSES,
    conversations,
    fact_sources,
    facts,
    messages,
    tickets,
)
from app.replay import sim
from tests.conftest import at, start_replay, stop_replay

CARLOS = "rsv-7d4f21c4d58c"
LOFT = "unt-01c572fed84c"


@pytest.fixture(scope="module")
def anyio_backend():
    return "asyncio"


@pytest.fixture(scope="module")
async def replay(module_env):
    import app.integrations.tavily as tavily

    async def fake_lookup(services, query, *, near=None, max_results=3):
        return [
            {
                "title": "Waschsalon am Kanal",
                "url": "https://waschsalon.example/kanal",
                "content": "Open every day 7-22, also Sundays",
            }
        ]

    original = tavily.lookup
    tavily.lookup = fake_lookup
    ctx, client, services = await start_replay()
    yield client, services
    tavily.lookup = original
    await stop_replay(ctx, client)


pytestmark = pytest.mark.anyio


async def to_carlos(services):
    async with services.db.tx() as tx:
        conv = [
            c["id"]
            for c in await tx.all(
                tx.select(conversations, conversations.c.reservation_id == CARLOS)
            )
        ]
        return await tx.all(
            tx.select(
                messages,
                messages.c.conversation_id.in_(conv),
                messages.c.direction == "out",
                messages.c.source != "pack",
                messages.c.category != "checkin_guide",
            ).order_by(messages.c.at, messages.c.id)
        )


async def test_s05_each_message_gets_its_own_honest_reply(replay):
    _, services = replay
    await sim.advance(services, to=at("2026-11-28T16:35:00+01:00"))
    sent = await to_carlos(services)
    after_1530 = [m for m in sent if m["at"] >= at("2026-11-28T15:30:00+01:00")]
    assert after_1530 and after_1530[0]["at"] <= at(
        "2026-11-28T15:40:00+01:00"
    )  # 10 minutes during the stay
    after_1548 = [m for m in sent if m["at"] >= at("2026-11-28T15:48:00+01:00")]
    assert after_1548 and after_1548[0]["at"] <= at("2026-11-28T15:58:00+01:00")
    assert any(
        "washing machine" in m["text"].lower() and "out of order" in m["text"].lower() for m in sent
    )
    assert not any("washing machine works" in m["text"].lower() for m in sent)
    texts = [m["text"] for m in sent]
    assert len(texts) == len(set(texts))  # no two messages say the same thing


async def test_s05_tickets_for_several_owners_and_one_repair(replay):
    _, services = replay
    async with services.db.tx() as tx:
        rows = await tx.all(
            tx.select(
                tickets, tickets.c.unit_id == LOFT, tickets.c.status.in_(OPEN_TICKET_STATUSES)
            )
        )
        decisions = await tx.all(
            tx.select(tickets, tickets.c.type == "decision", tickets.c.reservation_id == CARLOS)
        )
    owners = {(r["owner_type"], r["owner_ref"]) for r in rows + decisions}
    assert len(owners) >= 3, owners
    repairs = [r for r in rows if r["goal_key"] == "unit:kanalblick-loft:washing_machine:repair"]
    assert len(repairs) == 1 and repairs[0]["source"] == "pack"


async def test_s05_laundromat_is_a_claimed_fact_with_its_url(replay):
    _, services = replay
    async with services.db.tx() as tx:
        rows = await tx.all(tx.select(fact_sources, fact_sources.c.source_type == "web"))
        claimed = [await tx.get(facts, r["fact_id"]) for r in rows]
    assert rows and rows[0]["source_ref"].startswith("https://")
    assert all(f["status"] == "claimed" for f in claimed)
    assert any("waschsalon" in m["text"].lower() for m in await to_carlos(services))
