"""S08 (the double booking) and S12 (the old promise), replayed (plan section 28)."""

import pytest
import sqlalchemy as sa

from app.db.models import (
    conversations,
    holds,
    messages,
    payouts,
    reservation_changes,
    reservations,
    tickets,
)
from app.replay import conditions, sim
from tests.conftest import ADMIN_GC, ADMIN_GX, ADMIN_OPS, actor, at, start_replay, stop_replay

ROBERT = "rsv-e4c67947410e"
MEI = "rsv-35d51096e409"
OWEN = "rsv-4008fed7aa7f"
LOFT = "unt-01c572fed84c"


@pytest.fixture(scope="module")
def anyio_backend():
    return "asyncio"


@pytest.fixture(scope="module")
async def replay(module_env):
    ctx, client, services = await start_replay()
    yield client, services
    await stop_replay(ctx, client)


pytestmark = pytest.mark.anyio


async def outgoing(services, rid):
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
            ).order_by(messages.c.at, messages.c.id)
        )


async def test_s08_hold_before_offer_and_a_choice_for_central_ops(replay):
    client, services = replay
    async with services.db.tx() as tx:
        decision = await tx.first(
            tx.select(
                tickets,
                tickets.c.type == "decision",
                tickets.c.owner_ref == "central_ops",
                tickets.c.status == "open",
            )
        )
        active = await tx.all(tx.select(holds, holds.c.status == "active"))
    assert decision is not None
    options = {o["id"]: o for o in decision["decision"]["options"]}
    assert f"move_{ROBERT}" in options and f"move_{MEI}" in options
    assert options[f"move_{ROBERT}"]["args"]["then"]["args"]["to_unit_id"] == LOFT
    assert options[f"move_{MEI}"]["args"]["then"]["args"]["to_unit_id"] == "unt-04d1cfc2733a"
    assert {h["for_reservation"] for h in active} >= {ROBERT, MEI}
    # Hold before offer: nothing has been said to either guest yet.
    assert not await outgoing(services, ROBERT) and not await outgoing(services, MEI)


async def test_s08_move_committed_after_the_guests_yes(replay):
    client, services = replay
    async with services.db.tx() as tx:
        decision = await tx.first(
            tx.select(
                tickets,
                tickets.c.type == "decision",
                tickets.c.owner_ref == "central_ops",
                tickets.c.status == "open",
            )
        )
    r = await client.post(
        f"/api/v1/tickets/{decision['id']}/decide",
        json={"option_id": f"move_{ROBERT}"},
        headers=ADMIN_GC,
    )
    assert r.status_code == 403  # another team's decision
    r = await client.post(
        f"/api/v1/tickets/{decision['id']}/decide",
        json={"option_id": f"move_{ROBERT}"},
        headers=ADMIN_OPS,
    )
    assert r.status_code == 200, r.text
    await sim.advance(services, by_minutes=5)
    async with services.db.tx() as tx:
        consent = await tx.first(
            tx.select(
                tickets, tickets.c.kind == "guest_consent", tickets.c.reservation_id == ROBERT
            )
        )
    assert consent is not None and consent["status"] == "open"
    told = await outgoing(services, ROBERT)
    assert (
        told
        and "Washing machine" in told[-1]["text"]
        or "washing machine" in told[-1]["text"].lower()
    )
    guest = actor("guest", "guest:robert", reservation_ids=[ROBERT])
    home = (await client.get("/api/v1/guest", headers=guest)).json()
    assert any(c["id"] == consent["id"] for c in home["pending_consents"])
    r = await client.post(
        f"/api/v1/guest/consents/{consent['id']}", json={"answer": "yes"}, headers=guest
    )
    assert r.status_code == 200, r.text
    await sim.advance(services, by_minutes=5)
    async with services.db.tx() as tx:
        change = await tx.first(
            tx.select(reservation_changes, reservation_changes.c.reservation_id == ROBERT)
        )
        rsv = await tx.get(reservations, ROBERT)
        overlaps = await tx.all(
            sa.text(
                "select a.resource_id, b.resource_id from reservations a join reservations b on a.unit_id = b.unit_id "
                "and a.resource_id < b.resource_id and a.arrival_date < b.departure_date and b.arrival_date < a.departure_date "
                "where a.lifecycle_state in ('booked','confirmed','pre_checkin','during_stay') and b.lifecycle_state in ('booked','confirmed','pre_checkin','during_stay')"
            )
        )
        cleans = await tx.all(
            tx.select(
                tickets,
                tickets.c.unit_id == LOFT,
                tickets.c.trade == "cleaning",
                tickets.c.status.notin_(("cancelled",)),
            )
        )
        guides = await tx.all(
            tx.select(
                messages,
                messages.c.category == "checkin_guide",
                messages.c.conversation_id.in_(
                    sa.select(conversations.c.id).where(conversations.c.reservation_id == ROBERT)
                ),
            )
        )
        active = await tx.all(tx.select(holds, holds.c.status == "active"))
    assert change is not None and change["kind"] == "move" and rsv["unit_id"] == LOFT
    assert overlaps == []
    assert any(
        c["planned_at"] and c["planned_at"].date() <= at("2026-12-06T10:00:00+01:00").date()
        for c in cleans
    )
    assert any(g["held"] for g in guides) and any(
        g["delivery_status"] in ("scheduled", "queued") and not g["held"] for g in guides
    )
    assert not [
        h for h in active if h["for_reservation"] in (ROBERT, MEI)
    ]  # the other hold is released
    async with services.db.tx() as tx:
        assert not await conditions.holds(
            tx, services, "S08:5"
        )  # "someone is living here" never fires


async def test_s12_owen_answered_and_amount_split_across_two_teams(replay):
    client, services = replay
    sent = await outgoing(services, OWEN)
    assert sent and sent[0]["at"] < at("2026-11-28T15:00:00+01:00")
    async with services.db.tx() as tx:
        ask = await tx.first(
            tx.select(
                tickets,
                tickets.c.kind == "amount",
                tickets.c.reservation_id == OWEN,
                tickets.c.status == "open",
            )
        )
    assert ask["owner_ref"] == "guest_comm_de_at" and float(ask["decision"]["amount_eur"]) == 121
    assert "review" in (ask["decision"]["unusual"] or "").lower()  # shown to the decider
    r = await client.post(
        f"/api/v1/tickets/{ask['id']}/decide", json={"amount_eur": 121}, headers=ADMIN_GC
    )
    assert r.status_code == 403 and r.json()["error"]["details"]["your_limit_eur"] == 100
    r = await client.post(
        f"/api/v1/tickets/{ask['id']}/decide",
        json={"amount_eur": 100, "reason": "one night without heating"},
        headers=ADMIN_GC,
    )
    assert r.status_code == 200, r.text
    assert r.json()["remainder_ticket_id"]
    await sim.advance(services, by_minutes=5)
    async with services.db.tx() as tx:
        remainder = await tx.get(tickets, r.json()["remainder_ticket_id"])
        paid = await tx.all(tx.select(payouts, payouts.c.reservation_id == OWEN))
    assert (
        remainder["owner_ref"] == "guest_experience"
        and float(remainder["decision"]["amount_eur"]) == 21
    )
    assert [float(p["amount_eur"]) for p in paid] == [100.0]
    assert any("100" in m["text"] for m in await outgoing(services, OWEN))
    r = await client.post(
        f"/api/v1/tickets/{remainder['id']}/decide", json={"amount_eur": 21}, headers=ADMIN_GX
    )
    assert r.status_code == 200, r.text
