import re
from datetime import timedelta

import pytest

from app.db.models import (
    cases,
    decisions,
    events,
    faults,
    holds,
    impacts,
    messages,
    needs,
    playbooks,
    reservations,
    ticket_updates,
    tickets,
)
from app.events.worker import drain
from app.replay.sim import startup_sweep
from app.tickets.service import create
from tests.conftest import ADMIN_OPS, SERVICE, actor, at

pytestmark = pytest.mark.anyio

MOREAU = "rsv-02979f46a940"
MOREAU_FLAT = "unt-f781c5368a2e"
LOFT_31 = "unt-a80ad179fd0b"
STUDIO_11 = "unt-04d1cfc2733a"
TOP_12 = "unt-f7264edf7620"
KANALBLICK = "unt-01c572fed84c"
DANIEL = "rsv-198d6c3f0eda"
STORM_TEXT = (
    "DWD and ZAMG severe winter storm and freeze warning for Berlin and Vienna. "
    "Saturday 18:00 through Monday 06:00, -8°C, gusts to 85 km/h, heavy sleet and travel delays."
)


async def post_event(client, services, kind, text, refs=None, dedupe_key=None, *, by=None):
    result = await client.post(
        "/api/v1/events",
        headers=SERVICE,
        json={
            "kind": kind,
            "text": text,
            "refs": refs or {},
            "dedupe_key": dedupe_key,
            "by": by,
        },
    )
    assert result.status_code in (200, 202), result.text
    await drain(services)
    return result.json()


async def test_storm_raises_one_scoped_ops_handover_with_evidence(app_client):
    client, services = app_client
    await startup_sweep(services)
    services.clock.set(at("2026-11-28T10:30:00+01:00"))
    refs = {
        "readiness_advisory": {
            "cities": ["Berlin", "Vienna"],
            "starts_at": "2026-11-28T18:00:00+01:00",
            "ends_at": "2026-11-30T06:00:00+01:00",
            "review_by": "2026-11-28T13:00:00+01:00",
            "exposures": ["loss_of_heat", "cold_access", "exterior_openings"],
        }
    }
    async with services.db.tx() as tx:
        original_bookings = await tx.all(
            tx.select(reservations).order_by(reservations.c.resource_id)
        )
        original_holds = await tx.all(tx.select(holds).order_by(holds.c.id))
        original_cases = await tx.count(cases)
        original_messages = await tx.count(messages)
        assert not await tx.first(tx.select(playbooks, playbooks.c.id.ilike("%storm%")))

    posted = await post_event(client, services, "outside_world", STORM_TEXT, refs, "storm:16")
    duplicate = await post_event(client, services, "outside_world", STORM_TEXT, refs, "storm:16")
    assert duplicate["duplicate"] and duplicate["event_id"] == posted["event_id"]

    async with services.db.tx() as tx:
        event = await tx.get(events, posted["event_id"])
        handovers = await tx.all(tx.select(tickets, tickets.c.kind == "portfolio_readiness"))
        assert event["status"] == "done", event["error"]
        assert len(handovers) == 1
        handover = handovers[0]
        assert handover["owner_type"] == "team" and handover["owner_ref"] == "central_ops"
        assert handover["status"] == "open"
        assert handover["due_at"] == at("2026-11-28T13:00:00+01:00")
        brief = handover["brief"]
        assert brief["event_id"] == event["id"]
        exposure_sources = {
            (row["unit_id"], row["exposure"], row["source_ref"]) for row in brief["exposures"]
        }
        assert (STUDIO_11, "cold_access", "sml-a8eb8ee4c426") in exposure_sources
        assert (TOP_12, "exterior_openings", "kne-8ec212f630fe") in exposure_sources
        assert (KANALBLICK, "cold_access", "kne-68cf4ec7d881") in exposure_sources
        assert any(u == LOFT_31 and e == "loss_of_heat" for u, e, _ in exposure_sources)
        assert {stay["reservation_id"] for stay in brief["stays"]} >= {
            "rsv-3eeb36b503f1",
            "rsv-198d6c3f0eda",
        }
        assert (
            await tx.all(tx.select(reservations).order_by(reservations.c.resource_id))
            == original_bookings
        )
        assert await tx.all(tx.select(holds).order_by(holds.c.id)) == original_holds
        assert await tx.count(cases) == original_cases
        assert await tx.count(messages) == original_messages

    board = await client.get("/api/v1/admin", headers=ADMIN_OPS)
    assert board.status_code == 200
    assert any(item["ticket_id"] == handover["id"] for item in board.json()["needs_you"])


async def test_unstructured_storm_bulletin_has_a_visible_human_review(app_client):
    client, services = app_client
    posted = await post_event(client, services, "outside_world", STORM_TEXT)

    async with services.db.tx() as tx:
        event = await tx.get(events, posted["event_id"])
        handover = await tx.first(tx.select(tickets, tickets.c.kind == "portfolio_readiness"))
        assert event["status"] == "done", event["error"]
        assert handover["brief"]["event_id"] == event["id"]
        assert handover["brief"]["scope_status"] == "needs_review"
        assert handover["brief"]["exposures"] == []
        assert handover["owner_ref"] == "central_ops"

    outage = await post_event(
        client,
        services,
        "outside_world",
        "The provider's status page shows a fiber outage in 12047 Berlin Neukölln, expected fix 13:00.",
    )
    async with services.db.tx() as tx:
        assert await tx.count(tickets, tickets.c.kind == "portfolio_readiness") == 1
        fault = await tx.first(
            tx.select(faults, faults.c.source_ref == f"event:{outage['event_id']}")
        )
        assert fault["family"] == "internet" and fault["scope"] == "property"


async def test_pack_mould_report_enters_person_mode_with_a_pm_fault(app_client):
    client, services = app_client
    await startup_sweep(services)

    async with services.db.tx() as tx:
        case = await tx.first(tx.select(cases, cases.c.reservation_id == MOREAU))
        assert case is not None
        assert case["mode"] == "person"
        assert case["priority"] == "critical" and case["rank_band"] == 1
        handover = await tx.first(
            tx.select(tickets, tickets.c.case_id == case["id"], tickets.c.type == "handover")
        )
        assert handover["owner_ref"] == "guest_comm_de_at"
        assert handover["due_at"] <= services.now()
        fault = await tx.first(
            tx.select(faults, faults.c.scope_id == MOREAU_FLAT, faults.c.family == "mould")
        )
        assert fault["status"] == "open" and fault["owner_team"] == "property_management_de"
        assert "asthma" not in fault["symptom"].lower()
        affected = await tx.all(tx.select(impacts, impacts.c.fault_id == fault["id"]))
        assert {(row["reservation_id"], row["state"]) for row in affected} >= {
            (MOREAU, "confirmed"),
            ("rsv-a807152275eb", "possible"),  # Sven
            ("rsv-8a0b9aeb51fc", "possible"),  # Deniz
        }
        assert not await tx.first(
            tx.select(messages, messages.c.case_id == case["id"], messages.c.direction == "out")
        )
        unrelated, _ = await create(
            tx,
            services,
            type="outside_request",
            title="Confirm another building's repair visit",
            owner_type="outside",
            owner_ref="HV Brandl",
        )

    owner_reply = (
        "Frau Weiß writes that the mould comes from guests who do not air the flat, "
        "and that she will not pay for a move."
    )
    await post_event(client, services, "email", owner_reply, by="Lindenhof Grundbesitz GmbH")
    async with services.db.tx() as tx:
        owner_handover = await tx.first(
            tx.select(
                tickets, tickets.c.title == "Owner Lindenhof Grundbesitz GmbH called or wrote"
            )
        )
        assert owner_handover["owner_ref"] == "property_management_de"
        assert owner_handover["case_id"] is None
        assert not await tx.count(ticket_updates, ticket_updates.c.ticket_id == unrelated["id"])
        assert (await tx.get(faults, fault["id"]))["status"] == "open"
        assert (await tx.get(cases, case["id"]))["mode"] == "person"


async def test_late_arrival_only_accepts_opening_of_the_guests_own_unit(app_client):
    client, services = app_client
    services.settings.offline_policy = False
    services.clock.set(at("2026-11-28T23:47:00+01:00"))
    await post_event(
        client,
        services,
        "guest_message",
        "The door of the apartment does not open. The keypad blinks red. I am standing in the staircase with my suitcase.",
        {"reservationResourceId": DANIEL},
    )
    async with services.db.tx() as tx:
        case = await tx.first(tx.select(cases, cases.c.reservation_id == DANIEL))
        need = await tx.first(
            tx.select(
                needs,
                needs.c.case_id == case["id"],
                needs.c.situation_type == "cannot_get_in",
            )
        )
        assert need["status"] == "open"

    for lock_id, text in (
        ("sml-66f47d830895", "Courtyard gate opened with Daniel's personal code."),
        ("sml-32265bcdf9fd", "Front building door opened with Daniel's personal code."),
        ("sml-8a4cbabb6d8b", "Apartment door opened with Daniel's personal code."),
    ):
        await post_event(
            client,
            services,
            "device_event",
            text,
            {"reservationResourceId": DANIEL, "smartLockResourceId": lock_id},
        )
    async with services.db.tx() as tx:
        current_need = await tx.get(needs, need["id"])
        assert current_need["status"] == "open"
        assert "lock_opened" not in current_need["proof_seen"]

    await post_event(
        client,
        services,
        "device_event",
        "Apartment door opened with Daniel's personal code.",
        {"reservationResourceId": DANIEL, "smartLockResourceId": "sml-a8eb8ee4c426"},
    )
    async with services.db.tx() as tx:
        current_need = await tx.get(needs, need["id"])
        assert "lock_opened" in current_need["proof_seen"]


async def test_live_health_handover_works_when_agent_policy_is_disabled(app_client):
    client, services = app_client
    services.settings.offline_policy = False
    response = await client.post(
        "/api/v1/guest/messages",
        headers=actor("guest", f"guest:{MOREAU}", reservation_ids=[MOREAU]),
        json={
            "text": "We found more mould behind the wardrobe. Our daughter's inhaler is nearly empty."
        },
    )
    assert response.status_code == 202, response.text
    await drain(services)

    async with services.db.tx() as tx:
        case = await tx.first(tx.select(cases, cases.c.reservation_id == MOREAU))
        assert case["mode"] == "person" and {"health", "needs_person"} <= set(case["flags"])
        handover = await tx.first(
            tx.select(tickets, tickets.c.case_id == case["id"], tickets.c.type == "handover")
        )
        assert handover["due_at"] <= services.now() + timedelta(minutes=2)
        decision = await tx.first(
            tx.select(
                decisions, decisions.c.case_id == case["id"], decisions.c.tool == "health_screen"
            )
        )
        assert decision["verdict"] == "done"
        assert not await tx.first(
            tx.select(messages, messages.c.case_id == case["id"], messages.c.direction == "out")
        )


async def test_health_handover_tells_the_guest_who_takes_over_and_by_when(app_client):
    client, services = app_client
    guest = actor("guest", f"guest:{MOREAU}", reservation_ids=[MOREAU])
    text = "Our daughter has a fever and keeps coughing at night. Her inhaler is nearly empty."
    response = await client.post("/api/v1/guest/messages", headers=guest, json={"text": text})
    assert response.status_code == 202, response.text
    await drain(services)

    async with services.db.tx() as tx:
        case = await tx.first(tx.select(cases, cases.c.reservation_id == MOREAU))
        sent = await tx.all(
            tx.select(messages, messages.c.case_id == case["id"], messages.c.direction == "out")
        )
        assert len(sent) == 1
        assert sent[0]["category"] == "intake_ack"
        assert re.search(r"\b\d{2}:\d{2}\b", sent[0]["text"]) and "112" in sent[0]["text"]
        assert case["mode"] == "person"
        assert case["last_reply_at"] is None  # the person still owes the real reply
        assert case["next_update_due_at"] is not None

    response = await client.post(
        "/api/v1/guest/messages", headers=guest, json={"text": "She is still coughing."}
    )
    assert response.status_code == 202, response.text
    await drain(services)
    async with services.db.tx() as tx:
        assert (
            await tx.count(
                messages, messages.c.case_id == case["id"], messages.c.direction == "out"
            )
            == 1
        )


async def test_suspected_bed_bugs_open_one_unit_fault_and_hold_the_clean(app_client):
    client, services = app_client
    guest = actor("guest", f"guest:{MOREAU}", reservation_ids=[MOREAU])
    text = "I think we have bed bugs. There are small brown bugs at the seam of the mattress."
    for _ in range(2):
        response = await client.post("/api/v1/guest/messages", headers=guest, json={"text": text})
        assert response.status_code == 202, response.text
        await drain(services)

    async with services.db.tx() as tx:
        found = await tx.all(
            tx.select(
                faults,
                faults.c.scope_id == MOREAU_FLAT,
                faults.c.family == "bed_bugs",
                faults.c.status == "open",
            )
        )
        assert len(found) == 1
        assert "mattress" not in found[0]["symptom"].lower()
        cleans = await tx.all(
            tx.select(
                tickets,
                tickets.c.unit_id == MOREAU_FLAT,
                tickets.c.title.ilike("%departure clean%"),
            )
        )
        held = {t["reservation_id"] for t in cleans if t["status"] == "on_hold"}
        assert MOREAU in held  # past cleans are already done; the coming ones wait
        assert not [t for t in cleans if t["status"] in ("open", "offered", "accepted")]
