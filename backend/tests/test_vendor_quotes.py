"""Quote-first repair holds and the scoped decisions that release them."""

import asyncio
import json
from datetime import timedelta

import pytest

from app.db.models import events, ticket_updates, tickets
from tests.conftest import ADMIN_PM, actor
from tests.test_property_api import (
    LINDENHOF,
    PM_KANALBLICK,
    PM_LINDENHOF,
    PM_LINDENHOF_STEP_UP,
)
from tests.test_vendor_api import API, LOFT_31, SAT_10, as_vendor, ids, new_job, ticket

pytestmark = pytest.mark.anyio
VENDOR_NAME = "Haustechnik Kowalczyk"


async def quote_job(services, *, outside=True, **fields):
    vendor_id = (await ids(services))[VENDOR_NAME]
    job_id = await new_job(
        services,
        vendor_id,
        title="Repair the tap",
        trade="plumbing",
        unit_id=LOFT_31,
        kind="quote_request",
        proof_type="staff_note",
        budget_ceiling_eur=0,
        brief={"quote_required": True, "repair_outside_flat": outside},
        **fields,
    )
    return job_id, as_vendor(vendor_id)


async def post_quote(client, job_url, vendor, amount, note):
    response = await client.post(
        f"{job_url}/update", headers=vendor, json={"cost_estimate_eur": amount, "note": note}
    )
    assert response.status_code == 200, response.text
    return response.json()


async def test_exact_owner_can_release_the_quoted_job_once(app_client):
    client, services = app_client
    job_id, vendor = await quote_job(services)
    other_job_id, _ = await quote_job(services)
    job_url = f"{API}/vendor/tickets/{job_id}"
    response = await client.post(f"{job_url}/accept", headers=vendor, json={})
    assert response.status_code == 200, response.text
    response = await client.post(f"{job_url}/done", headers=vendor, json={"note": "Done"})
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "quote_required"
    for action, data in (
        ("done", {"note": "Done"}),
        ("proof", {"kind": "staff_note", "note": "Done"}),
    ):
        response = await client.post(
            f"{API}/tickets/{job_id}/{action}", headers=ADMIN_PM, json=data
        )
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "quote_required"

    scope = "Replace the tap valve, then test it for leaks."
    first, retry = await asyncio.gather(
        *(post_quote(client, job_url, vendor, 650.25, scope) for _ in range(2))
    )
    assert first == retry
    assert first["status"] == "on_hold"
    decision_id = first["decision_ticket_id"]
    approval_url = f"{API}/property/consents/{decision_id}"
    decision = await ticket(services, decision_id)
    assert decision["decision"]["property_ids"] == [LINDENHOF]
    assert decision["decision"]["for_ticket_id"] == job_id
    assert decision["decision"]["vendor"] == VENDOR_NAME
    assert decision["decision"]["amount_eur"] == 650.25
    assert decision["decision"]["quote_scope"] == scope
    async with services.db.tx() as tx:
        source = await tx.get(ticket_updates, decision["decision"]["quote_update_id"])
        assert source["ticket_id"] == job_id
        assert source["kind"] == "estimate"
        assert source["body"]["note"] == scope
        assert source["body"]["cost_estimate_eur"] == 650.25
        assert (
            await tx.count(tickets, tickets.c.decision["for_ticket_id"].as_integer() == job_id) == 1
        )

    response = await client.get(f"{API}/property/consents", headers=PM_LINDENHOF)
    consent = next(item for item in response.json()["items"] if item["id"] == decision_id)
    assert consent["job_id"] == job_id and consent["quote_scope"] == scope
    assert consent["quote_ref"] == f"ticket-update:{source['id']}"
    response = await client.post(approval_url, headers=PM_KANALBLICK, json={"answer": "yes"})
    assert response.status_code == 404
    wrong_owner = actor("property_manager", "wrong-owner", property_ids=[LINDENHOF], step_up=True)
    response = await client.post(approval_url, headers=wrong_owner, json={"answer": "yes"})
    assert response.status_code == 404
    response = await client.post(
        f"{API}/tickets/{decision_id}/decide", headers=ADMIN_PM, json={"answer": "yes"}
    )
    assert response.status_code == 403
    response = await client.post(approval_url, headers=PM_LINDENHOF, json={"answer": "yes"})
    assert response.status_code == 403 and response.json()["error"]["code"] == "step_up_required"
    response = await client.post(approval_url, headers=PM_LINDENHOF, json={"answer": "call_me"})
    assert response.status_code == 200 and response.json()["status"] == "open"
    held = await ticket(services, job_id)
    assert held["status"] == "on_hold" and held["budget_ceiling_eur"] == 0
    done = await client.post(f"{job_url}/done", headers=vendor, json={"note": "Done"})
    assert done.status_code == 409

    responses = await asyncio.gather(
        *(
            client.post(approval_url, headers=PM_LINDENHOF_STEP_UP, json={"answer": "yes"})
            for _ in range(2)
        )
    )
    assert sorted(response.status_code for response in responses) == [200, 409]
    approved = next(response for response in responses if response.status_code == 200)
    assert approved.json()["job_id"] == job_id
    released = await ticket(services, job_id)
    assert released["status"] == "accepted"
    assert float(released["budget_ceiling_eur"]) == 650.25
    assert released["owner_ref"] == held["owner_ref"]
    assert released["brief"]["quote"]["authorization"] == "owner_consent"
    assert (await ticket(services, other_job_id))["budget_ceiling_eur"] == 0
    async with services.db.tx() as tx:
        assert (
            await tx.count(
                events,
                events.c.refs["ticket_id"].as_integer() == job_id,
                events.c.refs["what"].astext == "quote_approved",
            )
            == 1
        )

    done = await client.post(f"{job_url}/done", headers=vendor, json={"note": "Valve replaced."})
    assert done.status_code == 200 and done.json()["status"] == "proven"


async def test_revised_quote_replaces_approval_and_decline_cancels_work(app_client):
    client, services = app_client
    job_id, vendor = await quote_job(services)
    job_url = f"{API}/vendor/tickets/{job_id}"
    assert (await client.post(f"{job_url}/accept", headers=vendor, json={})).status_code == 200
    missing_scope = await client.post(
        f"{job_url}/update", headers=vendor, json={"cost_estimate_eur": 650}
    )
    assert missing_scope.status_code == 422
    assert missing_scope.json()["error"]["code"] == "quote_scope_required"

    first = await post_quote(client, job_url, vendor, 650, "Replace the tap valve.")
    revised = await post_quote(client, job_url, vendor, 685, "Replace the tap valve and coupling.")
    first_id = first["decision_ticket_id"]
    revised_id = revised["decision_ticket_id"]
    assert first_id != revised_id
    assert (await ticket(services, first_id))["status"] == "cancelled"
    stale = await client.post(
        f"{API}/property/consents/{first_id}", headers=PM_LINDENHOF_STEP_UP, json={"answer": "yes"}
    )
    assert stale.status_code == 409
    response = await client.post(
        f"{API}/property/consents/{revised_id}", headers=PM_LINDENHOF_STEP_UP, json={"answer": "no"}
    )
    assert response.status_code == 200, response.text
    cancelled = await ticket(services, job_id)
    assert cancelled["status"] == "cancelled"
    assert cancelled["budget_ceiling_eur"] == 0
    assert cancelled["brief"]["quote"]["status"] == "declined"
    assert not cancelled["proof"]
    assert (await client.post(f"{job_url}/accept", headers=vendor, json={})).status_code == 409
    assert (await client.post(f"{job_url}/done", headers=vendor, json={})).status_code == 409


async def test_quote_within_policy_still_needs_guest_consent_for_an_occupied_flat(app_client):
    client, services = app_client
    services.clock.set(SAT_10)
    job_id, vendor = await quote_job(services, outside=False, planned_at=SAT_10)
    job_url = f"{API}/vendor/tickets/{job_id}"
    response = await client.post(
        f"{job_url}/accept", headers=vendor, json={"planned_at": SAT_10.isoformat()}
    )
    assert response.status_code == 409 and response.json()["error"]["code"] == "quote_required"
    assert (await client.post(f"{job_url}/accept", headers=vendor, json={})).status_code == 200
    detail = (await client.get(job_url, headers=vendor)).json()
    assert detail["how_to_get_in"] is None
    assert "quote" in detail["how_to_get_in_reason"]

    quote = await post_quote(client, job_url, vendor, 250, "Replace the tap valve.")
    assert quote["status"] == "accepted" and quote["decision_ticket_id"] is None
    job = await ticket(services, job_id)
    assert job["budget_ceiling_eur"] == 250 and job["brief"]["quote"]["authorization"] == "policy"
    detail = (await client.get(job_url, headers=vendor)).json()
    assert detail["how_to_get_in"] is None
    assert "guest" in detail["how_to_get_in_reason"]
    response = await client.post(f"{job_url}/done", headers=vendor, json={"note": "Done"})
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "guest_consent_required"


async def test_increase_to_an_internal_cap_requires_an_explicit_pm_decision(app_client):
    client, services = app_client
    vendor_id = (await ids(services))[VENDOR_NAME]
    vendor = as_vendor(vendor_id)
    job_id = await new_job(services, vendor_id, unit_id=LOFT_31, budget_ceiling_eur=200)
    job_url = f"{API}/vendor/tickets/{job_id}"
    assert (await client.post(f"{job_url}/accept", headers=vendor, json={})).status_code == 200
    quote = await post_quote(client, job_url, vendor, 250, "Replace the tap valve.")
    assert quote["status"] == "on_hold"
    decision_id = quote["decision_ticket_id"]
    decision = await ticket(services, decision_id)
    assert decision["kind"] == "choice" and decision["owner_ref"] == "property_management_de"

    url = f"{API}/tickets/{decision_id}/decide"
    admin_without_step_up = actor("admin", team="property_management_de")
    response = await client.post(url, headers=admin_without_step_up, json={"option_id": "go_ahead"})
    assert response.status_code == 403 and response.json()["error"]["code"] == "step_up_required"
    response = await client.post(url, headers=ADMIN_PM, json={"custom_text": "Try to reduce it."})
    assert response.status_code == 422
    assert (await ticket(services, job_id))["status"] == "on_hold"
    assert (await ticket(services, decision_id))["status"] == "open"

    response = await client.post(url, headers=ADMIN_PM, json={"option_id": "go_ahead"})
    assert response.status_code == 200, response.text
    assert response.json()["job_id"] == job_id
    job = await ticket(services, job_id)
    assert job["status"] == "accepted" and job["budget_ceiling_eur"] == 250
    assert job["brief"]["quote"]["authorization"] == "property_management"


async def test_vendor_entry_consent_is_native_idempotent_and_job_specific(app_client):
    client, services = app_client
    services.clock.set(SAT_10)
    job_id, vendor = await quote_job(services, outside=False)
    other_job_id, _ = await quote_job(services, outside=False)
    job_url = f"{API}/vendor/tickets/{job_id}"
    other_url = f"{API}/vendor/tickets/{other_job_id}"
    for url in (job_url, other_url):
        assert (await client.post(f"{url}/accept", headers=vendor, json={})).status_code == 200
        before_quote = await client.post(f"{url}/request-entry", headers=vendor, json={})
        assert before_quote.status_code == 409
        assert before_quote.json()["error"]["code"] == "quote_required"
        await post_quote(client, url, vendor, 250, "Replace the tap valve.")

    wrong_vendor = as_vendor((await ids(services))["CleanCrew Berlin"])
    assert (
        await client.post(f"{job_url}/request-entry", headers=wrong_vendor, json={})
    ).status_code == 404
    responses = await asyncio.gather(
        *(client.post(f"{job_url}/request-entry", headers=vendor, json={}) for _ in range(2))
    )
    assert all(response.status_code == 200 for response in responses), [r.text for r in responses]
    request, retry = (response.json() for response in responses)
    assert request == retry
    consent_id = request["consent_ticket_id"]
    consent = await ticket(services, consent_id)
    assert consent["kind"] == "guest_consent" and consent["status"] == "open"
    assert consent["unit_id"] == LOFT_31
    assert consent["decision"]["for_ticket_id"] == job_id
    async with services.db.tx() as tx:
        assert (
            await tx.count(
                tickets,
                tickets.c.kind == "guest_consent",
                tickets.c.decision["for_ticket_id"].as_integer() == job_id,
            )
            == 1
        )

    guest = actor(
        "guest", f"guest:{consent['reservation_id']}", reservation_ids=[consent["reservation_id"]]
    )
    dashboard = await client.get(f"{API}/guest", headers=guest)
    assert any(item["id"] == consent_id for item in dashboard.json()["pending_consents"])
    wrong_guest = actor("guest", "guest:another", reservation_ids=["another"])
    response = await client.post(
        f"{API}/guest/consents/{consent_id}", headers=wrong_guest, json={"answer": "yes"}
    )
    assert response.status_code == 404
    response = await client.post(
        f"{API}/cases/{consent['case_id']}/entry-consents/{consent_id}",
        json={"reservationResourceId": consent["reservation_id"], "answer": "yes"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["decisionTicketId"] == consent_id
    response = await client.post(f"{job_url}/request-entry", headers=vendor, json={})
    assert response.json()["status"] == "granted"
    assert response.json()["consent_ticket_id"] == consent_id
    allowed = await client.post(f"{job_url}/done", headers=vendor, json={"note": "Valve replaced."})
    assert allowed.status_code == 200 and allowed.json()["status"] == "proven"
    blocked = await client.post(
        f"{other_url}/done", headers=vendor, json={"note": "Valve replaced."}
    )
    assert blocked.status_code == 409
    assert blocked.json()["error"]["code"] == "guest_consent_required"

    response = await client.post(f"{other_url}/request-entry", headers=vendor, json={})
    assert response.status_code == 200, response.text
    other_consent_id = response.json()["consent_ticket_id"]
    response = await client.post(
        f"{API}/guest/consents/{other_consent_id}", headers=guest, json={"answer": "no"}
    )
    assert response.status_code == 200, response.text
    response = await client.post(f"{other_url}/request-entry", headers=vendor, json={})
    assert response.json()["status"] == "declined"
    assert response.json()["consent_ticket_id"] == other_consent_id
    blocked = await client.post(
        f"{other_url}/done", headers=vendor, json={"note": "Valve replaced."}
    )
    assert blocked.status_code == 409
    unrelated_id, _ = await quote_job(services, outside=False, reservation_id="another")
    unrelated_url = f"{API}/vendor/tickets/{unrelated_id}"
    assert (
        await client.post(f"{unrelated_url}/accept", headers=vendor, json={})
    ).status_code == 200
    await post_quote(client, unrelated_url, vendor, 250, "Replace the tap valve.")
    response = await client.post(f"{unrelated_url}/request-entry", headers=vendor, json={})
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "visit_stay_mismatch"

    async with services.db.tx() as tx:
        assert (
            await tx.count(
                events,
                events.c.refs["ticket_id"].as_integer() == job_id,
                events.c.refs["what"].astext == "entry_granted",
            )
            == 1
        )
        assert (
            await tx.count(
                events,
                events.c.refs["ticket_id"].as_integer() == other_job_id,
                events.c.refs["what"].astext == "entry_declined",
            )
            == 1
        )


def entry_cards(stream_text):
    return [
        json.loads(line.removeprefix("data: "))
        for frame in stream_text.split("\n\n")
        if "event: guest.entry_consent.updated" in frame.splitlines()
        for line in frame.splitlines()
        if line.startswith("data: ")
    ]


async def test_entry_chat_cards_replay_and_reject_replaced_requests(app_client):
    client, services = app_client
    services.clock.set(SAT_10)
    job_id, vendor = await quote_job(services, outside=False)
    url = f"{API}/vendor/tickets/{job_id}"
    assert (await client.post(f"{url}/accept", headers=vendor, json={})).status_code == 200
    await post_quote(client, url, vendor, 250, "Replace the tap valve.")
    response = await client.post(f"{url}/request-entry", headers=vendor, json={})
    assert response.status_code == 200, response.text
    first_id = response.json()["consent_ticket_id"]
    initial = await ticket(services, first_id)
    case_id, stay = initial["case_id"], initial["reservation_id"]
    first_event_id = next(
        item.id for item in services.bus.recent("decision.requested") if item.body["id"] == first_id
    )

    bootstrap = await client.get(f"{API}/bootstrap")
    [card] = bootstrap.json()["guestEntryConsents"]
    assert card["decisionTicketId"] == first_id and card["jobTicketId"] == job_id
    assert card["reservationResourceId"] == stay and card["caseId"] == str(case_id)
    assert card["status"] == "pending" and card["revision"] == 1
    assert card["vendorName"] == VENDOR_NAME and card["visitAt"] and card["requestedAt"]
    assert card["answer"] is None and card["answeredAt"] is None
    assert "amountEur" not in card and "budgetCeilingEur" not in card
    assert "250" not in card["question"]
    stream = await client.get(f"{API}/stream", params={"once": True})
    assert card in entry_cards(stream.text)

    legacy = await client.post(
        f"{API}/cases/{case_id}/consent",
        json={"reservationResourceId": stay, "kind": "entry", "termsSummary": card["question"]},
    )
    assert legacy.status_code == 409
    new_visit = SAT_10 + timedelta(minutes=15)
    response = await client.post(
        f"{url}/request-entry", headers=vendor, json={"planned_at": new_visit.isoformat()}
    )
    assert response.status_code == 200, response.text
    current_id = response.json()["consent_ticket_id"]
    assert current_id != first_id
    answer = {"reservationResourceId": stay, "answer": "yes"}
    obsolete = await client.post(f"{API}/cases/{case_id}/entry-consents/{first_id}", json=answer)
    assert obsolete.status_code == 409
    assert (await ticket(services, current_id))["status"] == "open"
    wrong_case = await client.post(f"{API}/cases/0/entry-consents/{current_id}", json=answer)
    assert wrong_case.status_code == 404

    current_url = f"{API}/cases/{case_id}/entry-consents/{current_id}"
    yes, no = await asyncio.gather(
        client.post(current_url, json=answer),
        client.post(current_url, json={**answer, "answer": "no"}),
    )
    assert sorted(response.status_code for response in (yes, no)) == [200, 409]
    decided = next(response.json() for response in (yes, no) if response.status_code == 200)
    assert decided["decisionTicketId"] == current_id and decided["revision"] == 2
    assert decided["answer"] in ("yes", "no") and decided["answeredAt"]
    assert decided["status"] == {"yes": "granted", "no": "declined"}[decided["answer"]]

    replay = await client.get(
        f"{API}/stream", params={"once": True}, headers={"Last-Event-ID": str(first_event_id)}
    )
    assert decided in entry_cards(replay.text)
    [old, current] = (await client.get(f"{API}/bootstrap")).json()["guestEntryConsents"]
    assert old["decisionTicketId"] == first_id and old["status"] == "cancelled"
    assert old["revision"] == 2 and current == decided

    later = SAT_10 + timedelta(minutes=45)
    response = await client.post(
        f"{url}/request-entry", headers=vendor, json={"planned_at": later.isoformat()}
    )
    assert response.status_code == 200, response.text
    expired_id = response.json()["consent_ticket_id"]
    services.clock.set(later + timedelta(hours=3))
    expired = await client.post(f"{API}/cases/{case_id}/entry-consents/{expired_id}", json=answer)
    assert expired.status_code == 409 and expired.json()["error"]["code"] == "expired"
    cards = (await client.get(f"{API}/bootstrap")).json()["guestEntryConsents"]
    expired_card = next(card for card in cards if card["decisionTicketId"] == expired_id)
    assert expired_card["status"] == "expired" and expired_card["revision"] == 2
