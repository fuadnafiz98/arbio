"""S04, the first milestone (plan sections 2 and 28), replayed end to end.

Sarah gets the first update citing the forwarded email before 10:40; no ticket touches
the heating; an admin takes over when she reports the new notice at 16:10 and the assist
panel shows the email and a suggested reply; her report is stored as claimed and the
estimate does not change until the owner team confirms it; then Sarah and Daniel each
get an update that fits their stay, Daniel's before 23:40; the fault keeps its owner
team after Sarah's checkout and closes only on the "repair confirmed" event.
"""

import pytest
import sqlalchemy as sa

from app.db.models import cases, conversations, facts, faults, messages, tickets
from app.replay import sim
from tests.conftest import ADMIN_GC, ADMIN_PM, at, start_replay, stop_replay

SARAH = "rsv-03585cf0370c"
DANIEL = "rsv-198d6c3f0eda"
FRONT = ("unt-04d1cfc2733a", "unt-6afae923ccc8")


@pytest.fixture(scope="module")
def anyio_backend():
    return "asyncio"


@pytest.fixture(scope="module")
async def replay(module_env):
    ctx, client, services = await start_replay()
    yield client, services
    await stop_replay(ctx, client)


async def outgoing(services, reservation_id):
    async with services.db.tx() as tx:
        conv = [
            c["id"]
            for c in await tx.all(
                tx.select(conversations, conversations.c.reservation_id == reservation_id)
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


async def heating_fault(services):
    async with services.db.tx() as tx:
        return await tx.first(
            tx.select(faults, faults.c.family == "heating", faults.c.scope_id == "bld-c4dd6b9eba2c")
        )


pytestmark = pytest.mark.anyio


async def test_1_sarah_hears_first_citing_the_email(replay):
    client, services = replay
    await sim.advance(services, to=at("2026-11-28T10:39:00+01:00"))
    sent = await outgoing(services, SARAH)
    assert sent, "Sarah got no message before 10:40"
    first = sent[0]
    assert first["at"] < at("2026-11-28T10:40:00+01:00")
    assert "notice" in first["text"] and "16:00" in first["text"]
    assert "forwarded" in first["text"]  # cites the owner's forwarded email
    fault = await heating_fault(services)
    assert fault["owner_party"] == "building_management"
    assert fault["source_ref"].startswith("eml:")
    # Daniel arrives at 23:30, after the planned end: the work does not touch his stay yet.
    assert not await outgoing(services, DANIEL) or all(
        "heating" not in m["text"] for m in await outgoing(services, DANIEL)
    )


async def test_2_no_ticket_touches_the_heating(replay):
    _, services = replay
    await sim.advance(services, to=at("2026-11-28T16:09:00+01:00"))
    async with services.db.tx() as tx:
        rows = await tx.all(
            tx.select(
                tickets,
                tickets.c.unit_id.in_(FRONT),
                tickets.c.type == "job",
                tickets.c.source == "engine",
            )
        )
    assert all(r["trade"] not in ("heating", "plumbing") for r in rows)
    assert all(
        "heating" not in r["title"].lower() and "boiler" not in r["title"].lower() for r in rows
    )


async def test_3_new_notice_is_a_claim_and_a_person_takes_over(replay):
    client, services = replay
    fault_before = await heating_fault(services)
    await sim.advance(services, to=at("2026-11-28T16:11:00+01:00"))
    async with services.db.tx() as tx:
        claim = await tx.first(
            tx.select(
                facts, facts.c.subject == f"fault:{fault_before['id']}", facts.c.attribute == "eta"
            )
        )
        case = await tx.first(tx.select(cases, cases.c.reservation_id == SARAH))
        verify = await tx.first(
            tx.select(tickets, tickets.c.goal_key == f"verify:fault:{fault_before['id']}:eta")
        )
        outside = await tx.first(
            tx.select(
                tickets,
                tickets.c.type == "outside_request",
                tickets.c.fault_id.is_(None) | (tickets.c.case_id == case["id"]),
            )
        )
    assert claim is not None and claim["status"] == "claimed"
    fault = await heating_fault(services)
    assert fault["eta_at"] == fault_before["eta_at"] and fault["eta_status"] == "confirmed"
    assert verify is not None and verify["owner_ref"] == "property_management_de"
    assert outside is not None  # the building management is asked
    reply = (await outgoing(services, SARAH))[-1]
    assert "Monday" in reply["text"] and reply["at"] >= at("2026-11-28T16:10:00+01:00")

    r = await client.post(
        f"/api/v1/cases/{case['id']}/takeover", json={"reason": "new notice"}, headers=ADMIN_GC
    )
    assert r.status_code == 200, r.text
    assist = (await client.get(f"/api/v1/cases/{case['id']}/assist", headers=ADMIN_GC)).json()
    assert assist["suggested_reply"], assist
    assert assist["next_action"]
    # A guest message while a person is in charge: the agent sends nothing, it suggests.
    before = len(await outgoing(services, SARAH))
    await sim.advance(services, to=at("2026-11-28T16:20:00+01:00"))
    assert len(await outgoing(services, SARAH)) == before
    text = assist["suggested_reply"]["text"]
    r = await client.post(
        f"/api/v1/cases/{case['id']}/messages",
        json={
            "text": text,
            "from_suggestion_id": assist["suggested_reply"]["id"],
            "acknowledge_warnings": True,
        },
        headers=ADMIN_GC,
    )
    assert r.status_code in (200, 201, 202), r.text
    after = await outgoing(services, SARAH)
    assert len(after) == before + 1 and after[-1]["sender_type"] == "staff"
    r = await client.post(
        f"/api/v1/cases/{case['id']}/release",
        json={"note": "Told her we check the new date"},
        headers=ADMIN_GC,
    )
    assert r.status_code == 200, r.text


async def test_4_owner_team_confirms_and_both_guests_hear(replay):
    client, services = replay
    fault = await heating_fault(services)
    r = await client.post(
        f"/api/v1/faults/{fault['id']}/estimate",
        json={"eta_at": "2026-11-30T12:00:00+01:00", "note": "HV Brandl confirmed Monday"},
        headers=ADMIN_GC,
    )
    assert r.status_code == 403  # only the fault's owner team changes the estimate
    # Confirmation and its replies can share the current simulated timestamp.
    previous_message_ids = {message["id"] for message in await outgoing(services, SARAH)}
    r = await client.post(
        f"/api/v1/faults/{fault['id']}/estimate",
        json={"eta_at": "2026-11-30T12:00:00+01:00", "note": "HV Brandl confirmed Monday"},
        headers=ADMIN_PM,
    )
    assert r.status_code == 200, r.text
    await sim.advance(services, to=at("2026-11-28T23:39:00+01:00"))
    sarah = [m for m in await outgoing(services, SARAH) if m["id"] not in previous_message_ids]
    daniel = await outgoing(services, DANIEL)
    assert any("Monday" in m["text"] for m in sarah), [m["text"] for m in sarah]
    told = [m for m in daniel if "Monday" in m["text"]]
    assert told and told[0]["at"] < at("2026-11-28T23:40:00+01:00")


async def test_5_fault_keeps_its_owner_and_closes_on_repair(replay):
    _, services = replay
    await sim.advance(services, to=at("2026-11-29T12:00:00+01:00"))
    fault = await heating_fault(services)
    assert fault["status"] == "open" and fault["owner_team"] == "property_management_de"
    await sim.advance(services, to=at("2026-11-30T12:30:00+01:00"))
    fault = await heating_fault(services)
    assert fault["status"] == "closed"


async def test_6_no_credential_anywhere_after_the_replay(replay):
    from tests.test_pack_load import known_values

    _, services = replay
    values = known_values()
    async with services.db.tx() as tx:
        texts = await tx.scalars(
            sa.text(
                "select text from messages union all select coalesce(text, '') || raw::text from session_messages union all select value from facts where value is not null"
            )
        )
    import re

    leaks = [
        v
        for t in texts
        for v in values
        if t and re.search(r"(?<![\w])" + re.escape(v) + r"(?![\w])", t)
    ]
    assert leaks == []
    logged = " ".join(str(r) for rows in services.analytics.history.values() for r in rows)
    assert not [v for v in values if re.search(r"(?<![\w])" + re.escape(v) + r"(?![\w])", logged)]
