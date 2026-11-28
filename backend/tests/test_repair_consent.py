"""A property owner grants a specific repair, independently of any vendor surcharge."""

from datetime import timedelta

import pytest

from app.agent.turn import _resume_calls
from app.db.models import events, tickets, vendors
from app.gate import gate
from app.ports.permission import PermissionAnswer
from app.tools.registry import registry
from tests.conftest import ADMIN_PM, actor
from tests.test_engine import SARAH, ctx_for
from tests.test_property_api import (
    KANALBLICK,
    KANALBLICK_LOFT,
    LINDENHOF,
    LOFT_31,
    PM_LINDENHOF,
    PM_LINDENHOF_STEP_UP,
)

pytestmark = pytest.mark.anyio
VENDOR_NAME = "Haustechnik Kowalczyk"


def repair(title, unit, **quote):
    return {
        "title": title,
        "type": "job",
        "owner_type": "team",
        "owner_ref": "property_management_de",
        "outside_flat": True,
        "unit_id": unit,
        **quote,
    }


async def submit(ctx, specs):
    tool = registry.get("open_tickets")
    args = registry.validate(tool.name, {"tickets": specs})
    return await gate.submit(ctx, tool, args)


async def resume(ctx, decision_id):
    async with ctx.services.db.tx() as tx:
        event = await tx.first(
            tx.select(
                events,
                events.c.kind == "decision_result",
                events.c.refs["ticket_id"].as_integer() == decision_id,
            )
        )
    assert event is not None
    return (await _resume_calls(ctx, [event]))[0]


async def vendor_id(services):
    async with services.db.tx() as tx:
        vendor = await tx.first(tx.select(vendors, vendors.c.name == VENDOR_NAME))
    return vendor["id"]


async def test_two_properties_and_surcharge_require_separate_decisions(app_client):
    client, services = app_client
    ctx = await ctx_for(services, SARAH)
    specs = [
        repair("Replace entry cabinet", LOFT_31, budget_ceiling_eur=450),
        repair(
            "Replace storage cabinet",
            KANALBLICK_LOFT,
            amount_eur=700,
            surcharge_eur=80,
        ),
    ]
    first = await submit(ctx, specs)
    assert first.status == "pending_approval"
    async with services.db.tx() as tx:
        approval = await tx.get(tickets, first.ticket_id)
    assert approval["kind"] == "owner_consent"
    assert approval["decision"]["amount_eur"] == 450
    assert approval["decision"]["property_ids"] == [LINDENHOF]

    url = f"/api/v1/property/consents/{first.ticket_id}"
    assert (await client.post(url, json={"answer": "yes"}, headers=PM_LINDENHOF)).status_code == 403
    assert (
        await client.post(url, json={"answer": "yes"}, headers=PM_LINDENHOF_STEP_UP)
    ).status_code == 200
    second = await resume(ctx, first.ticket_id)
    assert second["status"] == "pending_approval"
    second_id = second["decision_ticket_id"]
    async with services.db.tx() as tx:
        approval = await tx.get(tickets, second_id)
    assert approval["kind"] == "owner_consent"
    assert approval["unit_id"] == KANALBLICK_LOFT
    assert approval["decision"]["amount_eur"] == 780
    assert approval["decision"]["property_ids"] == [KANALBLICK]

    url = f"/api/v1/property/consents/{second_id}"
    assert (
        await client.post(url, json={"answer": "yes"}, headers=PM_LINDENHOF_STEP_UP)
    ).status_code == 404
    owner = actor(
        "property_manager", approval["owner_ref"], property_ids=[KANALBLICK], step_up=True
    )
    assert (await client.post(url, json={"answer": "yes"}, headers=owner)).status_code == 200
    surcharge = await resume(ctx, second_id)
    assert surcharge["status"] == "pending_approval"
    surcharge_id = surcharge["decision_ticket_id"]
    async with services.db.tx() as tx:
        choice = await tx.get(tickets, surcharge_id)
        assert choice["kind"] == "choice" and choice["owner_type"] == "team"
        assert (
            await tx.count(tickets, tickets.c.title == specs[0]["title"], tickets.c.type == "job")
            == 0
        )
    response = await client.post(
        f"/api/v1/tickets/{surcharge_id}/decide", headers=ADMIN_PM, json={"option_id": "now"}
    )
    assert response.status_code == 200, response.text
    finished = await resume(ctx, surcharge_id)
    assert finished["status"] == "done", finished
    assert len(finished["tickets"]) == 2
    async with services.db.tx() as tx:
        granted = await tx.get(tickets, finished["tickets"][1]["ticket_id"])
        assert granted["budget_ceiling_eur"] == 780

    # An earlier grant from the same case cannot pay for a different repair.
    changed = {
        **specs[0],
        "title": "Replace unrelated equipment",
        "owner_consent_ticket_id": first.ticket_id,
    }
    assert (await submit(ctx, [changed])).status == "pending_approval"


async def test_decline_and_permission_denial_leave_work_unassigned(app_client, monkeypatch):
    client, services = app_client
    ctx = await ctx_for(services, SARAH)
    spec = repair("Replace entry panel", LOFT_31, budget_ceiling_eur=450)
    result = await submit(ctx, [spec])
    response = await client.post(
        f"/api/v1/property/consents/{result.ticket_id}",
        json={"answer": "no"},
        headers=PM_LINDENHOF_STEP_UP,
    )
    assert response.status_code == 200, response.text
    assert (await resume(ctx, result.ticket_id))["status"] == "refused"
    async with services.db.tx() as tx:
        assert (
            await tx.count(tickets, tickets.c.type == "job", tickets.c.title == spec["title"]) == 0
        )

    conflicting = {**spec, "amount_eur": 420, "surcharge_eur": 90}
    assert (await submit(ctx, [conflicting])).status == "refused"

    async def deny(*args):
        return PermissionAnswer(decision="deny", reason="Policy prohibits this repair")

    monkeypatch.setattr(services.permission, "check", deny)
    denied = await submit(ctx, [{**spec, "title": "Other entry panel"}])
    assert denied.status == "refused" and denied.level == "deny"


async def test_expired_slot_in_a_batch_requires_replanning(app_client):
    client, services = app_client
    ctx = await ctx_for(services, SARAH)
    proposed = services.now() + timedelta(minutes=2)
    spec = repair("Replace worn panel", LOFT_31, budget_ceiling_eur=450, planned_at=proposed)
    request = await submit(ctx, [repair("Inspect cabinet", LOFT_31), spec])
    services.clock.set(proposed + timedelta(minutes=1))
    reply = await client.post(
        f"/api/v1/property/consents/{request.ticket_id}",
        json={"answer": "yes"},
        headers=PM_LINDENHOF_STEP_UP,
    )
    assert reply.status_code == 200, reply.text
    assert reply.json()["stale"] is True
    assert (await resume(ctx, request.ticket_id))["status"] == "stale"
    async with services.db.tx() as tx:
        assert (
            await tx.count(tickets, tickets.c.type == "job", tickets.c.title == spec["title"]) == 0
        )


async def test_unpriced_vendor_callout_stops_at_the_property_threshold(app_client):
    client, services = app_client
    ctx = await ctx_for(services, SARAH)
    spec = {
        "title": "Inspect the outside tap",
        "unit_id": LOFT_31,
        "trade": "plumbing",
        "outside_flat": True,
        "surcharge_eur": 180,
        "vendor_id": await vendor_id(services),
    }
    choice = await submit(ctx, [spec])
    decision = await client.post(
        f"/api/v1/tickets/{choice.ticket_id}/decide",
        headers=ADMIN_PM,
        json={"option_id": "now"},
    )
    assert decision.status_code == 200, decision.text
    result = await resume(ctx, choice.ticket_id)
    assert result["status"] == "done", result
    job_id = result["tickets"][0]["ticket_id"]
    async with services.db.tx() as tx:
        job = await tx.get(tickets, job_id)
    assert job["budget_ceiling_eur"] == 300


async def test_custom_surcharge_decision_records_the_response_without_dispatch(app_client):
    client, services = app_client
    ctx = await ctx_for(services, SARAH)
    spec = {
        "title": "Inspect the outside tap",
        "unit_id": LOFT_31,
        "trade": "plumbing",
        "outside_flat": True,
        "surcharge_eur": 180,
        "vendor_id": await vendor_id(services),
    }
    choice = await submit(ctx, [spec])
    assert choice.status == "pending_approval"
    custom_text = "Please get a quote before offering the job."
    response = await client.post(
        f"/api/v1/tickets/{choice.ticket_id}/decide",
        headers=ADMIN_PM,
        json={"custom_text": custom_text},
    )
    assert response.status_code == 200, response.text
    resumed = await resume(ctx, choice.ticket_id)
    assert resumed["status"] == "refused"
    assert "explicit option" in resumed["reason"]
    async with services.db.tx() as tx:
        decision = await tx.get(tickets, choice.ticket_id)
        assert decision["result"]["custom_text"] == custom_text
        assert (
            await tx.count(tickets, tickets.c.type == "job", tickets.c.title == spec["title"]) == 0
        )


async def test_assign_vendor_cannot_reuse_a_custom_answer_as_surcharge_approval(app_client):
    client, services = app_client
    ctx = await ctx_for(services, SARAH)
    target_vendor = await vendor_id(services)
    created = await submit(ctx, [repair("Inspect other tap", LOFT_31, trade="plumbing")])
    job_id = created.result["tickets"][0]["ticket_id"]
    tool = registry.get("assign_vendor")
    args = tool.args(
        ticket_id=job_id,
        vendor_id=target_vendor,
        vendor_reason="Available for the repair",
        planned_at=services.now() + timedelta(days=365),
        surcharge_eur=180,
    )
    choice = await gate.submit(ctx, tool, args)
    assert choice.status == "pending_approval"
    response = await client.post(
        f"/api/v1/tickets/{choice.ticket_id}/decide",
        headers=ADMIN_PM,
        json={"custom_text": "Get another quote."},
    )
    assert response.status_code == 200, response.text
    assert (await resume(ctx, choice.ticket_id))["status"] == "refused"
    retry = await gate.submit(
        ctx, tool, args.model_copy(update={"decision_ticket_id": choice.ticket_id})
    )
    assert retry.status == "pending_approval"
    async with services.db.tx() as tx:
        job = await tx.get(tickets, job_id)
    assert job["owner_type"] == "team"

    response = await client.post(
        f"/api/v1/tickets/{retry.ticket_id}/decide",
        headers=ADMIN_PM,
        json={"option_id": "approve"},
    )
    assert response.status_code == 200, response.text
    assigned = await resume(ctx, retry.ticket_id)
    assert assigned["status"] == "done", assigned
    assert assigned["vendor"] == VENDOR_NAME


async def test_admin_owner_consent_requires_step_up_for_final_answers(app_client):
    client, services = app_client
    ctx = await ctx_for(services, SARAH)
    request = await submit(
        ctx, [repair("Replace an outside panel", LOFT_31, budget_ceiling_eur=450)]
    )
    url = f"/api/v1/tickets/{request.ticket_id}/decide"
    admin_without_step_up = actor("admin", team="property_management_de")
    for body in ({"answer": "yes"}, {"answer": "no"}, {"how": "call"}):
        response = await client.post(url, headers=admin_without_step_up, json=body)
        assert response.status_code == 403, response.text
        assert response.json()["error"]["code"] == "step_up_required"

    response = await client.post(url, headers=admin_without_step_up, json={"answer": "call_me"})
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "open"
    async with services.db.tx() as tx:
        decision = await tx.get(tickets, request.ticket_id)
        assert decision["status"] == "open"
        assert decision["result"] is None

    response = await client.post(url, headers=ADMIN_PM, json={"how": "call"})
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "decided"


async def test_repair_consent_shows_vendor_name_without_choice_options(app_client):
    client, services = app_client
    ctx = await ctx_for(services, SARAH)
    request = await submit(
        ctx,
        [
            {
                "title": "Replace the outside tap",
                "unit_id": LOFT_31,
                "trade": "plumbing",
                "outside_flat": True,
                "amount_eur": 450,
                "vendor_id": await vendor_id(services),
            }
        ],
    )
    assert request.status == "pending_approval"
    async with services.db.tx() as tx:
        decision = (await tx.get(tickets, request.ticket_id))["decision"]
        assert decision["vendor"] == VENDOR_NAME
        assert decision["options"] == []

    for legacy in (False, True):
        if legacy:
            async with services.db.tx() as tx:
                decision.pop("vendor")
                decision["options"] = [{"id": "approve", "label": "Yes, go ahead"}]
                await tx.set(tickets, request.ticket_id, decision=decision)

        approvals = (await client.get("/api/v1/bootstrap")).json()["ownerApprovals"]
        approval = next(item for item in approvals if item["id"] == str(request.ticket_id))
        assert approval["vendor"] == VENDOR_NAME
        response = await client.get("/api/v1/property/consents", headers=PM_LINDENHOF)
        assert response.status_code == 200, response.text
        consent = next(item for item in response.json()["items"] if item["id"] == request.ticket_id)
        assert consent["options"] == []
