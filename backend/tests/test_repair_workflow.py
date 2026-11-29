"""Exercise the browser repair workflow with a scripted model and real application services."""

import json

import pytest
from pydantic import SecretStr

from app.db.models import cases, decisions, events, needs, reply_drafts, ticket_updates, tickets
from app.events.worker import drain
from app.llm import gemini
from app.llm.types import ModelOutput, ToolCall
from app.replies.brief import Brief, Point
from app.replies.critic import CriticOut
from app.replies.draft import DraftOut
from app.replies.pipeline import run_pipeline
from app.routing.split import SplitResult
from tests.conftest import ADMIN_GC, actor

pytestmark = pytest.mark.anyio
STAY = "rsv-03585cf0370c"  # The building manages heating, not this flat's tap.
REQUEST = "The outside tap for our flat is leaking. Can someone repair it?"


async def repair_model(api_key, model, tier, prompt, tools, schema, *, force_tool, seed, **_):
    """Choose a directory result and recover from a refused, unsupported price."""
    if schema is SplitResult:
        data = SplitResult.model_validate(
            {
                "language": "en",
                "flags": [],
                "needs": [{"summary": "Broken outside tap", "situation_type": "something_broken"}],
            }
        )
    elif schema is DraftOut:
        brief = json.loads(prompt.turns[-1].text)["brief"]
        text = " ".join(point["text_en"] for point in brief["points"])
        data = DraftOut(text=text, translation_en=text)
    elif schema is CriticOut:
        data = CriticOut(score=1)
    else:
        assert schema is None
        latest = next(
            t for t in reversed(prompt.turns) if t.text and t.text.startswith("New event:")
        )
        calls = []
        if REQUEST in latest.text:
            last = prompt.turns[-1]
            if last is latest:
                calls.append(ToolCall("find_vendors", {"trade": "plumbing"}))
            elif last.tool_name == "find_vendors" or (
                last.tool_name == "open_tickets" and last.tool_result.get("status") == "refused"
            ):
                directory = next(
                    turn
                    for turn in reversed(prompt.turns)
                    if turn.tool_name == "find_vendors" and turn.tool_result is not None
                )
                top = directory.tool_result["candidates"][0]
                estimate = (
                    {"budget_ceiling_eur": 650}
                    if last.tool_name == "find_vendors"
                    else {"quote_required": True}
                )
                calls.append(
                    ToolCall(
                        "open_tickets",
                        {
                            "tickets": [
                                {
                                    "title": "Repair the outside tap",
                                    "trade": "plumbing",
                                    "outside_flat": True,
                                    "proof_type": "photo",
                                    "vendor_id": top["vendor_id"],
                                    "vendor_reason": "Highest-ranked local plumber",
                                    **estimate,
                                }
                            ]
                        },
                    )
                )
        for call in calls:
            assert call.name in {tool.name for tool in tools}
        return ModelOutput(
            text=None if calls else "Done.", tool_calls=calls, tier=tier, model=model
        )
    return ModelOutput(
        text=data.model_dump_json(), data=data, tool_calls=[], tier=tier, model=model
    )


@pytest.mark.parametrize("human_takes_over", [False, True], ids=["agent", "staff"])
async def test_guest_repair_through_consent_and_vendor_proof(
    app_client, monkeypatch, tmp_path, human_takes_over
):
    client, services = app_client
    monkeypatch.setattr(gemini, "generate", repair_model)
    monkeypatch.setattr(services.settings, "llm_enabled", True)
    monkeypatch.setattr(services.settings, "gemini_api_key", SecretStr("scripted-test"))
    monkeypatch.setattr(services.settings, "upload_dir", tmp_path)
    for tier in (1, 2, 3):
        monkeypatch.setattr(services.settings, f"llm_tier{tier}_model", f"scripted-tier-{tier}")

    sent = await client.post(f"/api/v1/conversations/{STAY}/messages", json={"body": REQUEST})
    await drain(services)
    assert sent.status_code == 200, sent.text
    case_id = sent.json()["case"]["id"]
    snapshot = (await client.get("/api/v1/bootstrap")).json()
    assert not any(a["caseId"] == case_id for a in snapshot["ownerApprovals"])
    [job] = [j for j in snapshot["jobs"] if j["caseId"] == case_id]
    assert job["rawStatus"] == "offered"
    assert job["proofType"] == "photo"
    calls = services.analytics.history["llm_calls"]
    assert any(c["purpose"] == "split" and c["model"] == "scripted-tier-1" for c in calls)
    assert any(c["purpose"] == "turn" and c["model"].startswith("scripted-") for c in calls)
    async with services.db.tx() as tx:
        stored_job = await tx.get(tickets, job["ticketId"])
        assert stored_job["kind"] == "quote_request"
        assert stored_job["brief"]["quote_required"] is True
        assert stored_job["budget_ceiling_eur"] == 0
        assert stored_job["planned_at"] is None
        assert stored_job["cost_estimate_eur"] is None
        refusals = await tx.all(
            tx.select(
                decisions,
                decisions.c.case_id == int(case_id),
                decisions.c.tool == "open_tickets",
                decisions.c.verdict == "refused",
            )
        )
        assert any(r["result"].get("rule") == 5 for r in refusals)

    vendor = actor("vendor", f"vendor:{job['vendorId']}", vendor_id=job["vendorId"])
    job_url = f"/api/v1/vendor/tickets/{job['ticketId']}"
    accept = await client.post(f"{job_url}/accept", json={}, headers=vendor)
    assert accept.status_code == 200, accept.text
    quote = await client.post(
        f"{job_url}/update",
        json={"note": "Replace the leaking tap and test the connection", "cost_estimate_eur": 650},
        headers=vendor,
    )
    assert quote.status_code == 200, quote.text
    assert quote.json()["status"] == "on_hold"
    blocked = await client.post(f"{job_url}/done", json={"note": "Replaced."}, headers=vendor)
    assert blocked.status_code == 409, blocked.text
    await drain(services)
    snapshot = (await client.get("/api/v1/bootstrap")).json()
    [approval] = [a for a in snapshot["ownerApprovals"] if a["caseId"] == case_id]
    assert approval["status"] == "pending"
    assert approval["amountEur"] == 650
    consent = await client.post(
        f"/api/v1/property/consents/{approval['id']}",
        json={"answer": "yes"},
        headers=actor(
            "property_manager",
            approval["ownerActorSub"],
            property_ids=[approval["propertyId"]],
            step_up=True,
        ),
    )
    assert consent.status_code == 200, consent.text
    assert consent.json()["job_id"] == job["ticketId"]
    await drain(services)

    snapshot = (await client.get("/api/v1/bootstrap")).json()
    [approved_job] = [j for j in snapshot["jobs"] if j["caseId"] == case_id]
    assert approved_job["ticketId"] == job["ticketId"]
    assert approved_job["rawStatus"] == "accepted"
    assert approved_job["approvedQuoteDecisionId"] == int(approval["id"])
    async with services.db.tx() as tx:
        [notice] = await tx.all(
            tx.select(reply_drafts, reply_drafts.c.idem_key.like("repair-authorized:%"))
        )
        assert notice["status"] == "sent"
        assert any(c["name"] == "repair_authorized" and c["passed"] for c in notice["checks"])
        assert approval["vendor"] in notice["final"]
        assert "650" not in notice["final"]
    # A model can propose this point key and invent a source before the plumber submits proof.
    async with services.db.tx() as tx:
        case = await tx.get(cases, int(case_id))
        [need] = await tx.all(tx.select(needs, needs.c.case_id == int(case_id)))
        unsupported = await run_pipeline(
            tx,
            services,
            case=case,
            mode="agent",
            idem_key="unsupported-repair",
            brief=Brief(
                points=[
                    Point(
                        key="repair_work_reported",
                        need_id=need["id"],
                        fact_status="confirmed",
                        text_en="The technician has reported completing the repair.",
                        source=f"ticket:{job['ticketId']}",
                    )
                ]
            ),
        )
        assert unsupported["status"] == "blocked" and unsupported["message_id"] is None
        assert any(
            c["name"] == "repair_work_proven" and not c["passed"] for c in unsupported["checks"]
        )
    if human_takes_over:
        takeover = await client.post(f"/api/v1/cases/{case_id}/takeover", json={}, headers=ADMIN_GC)
        assert takeover.status_code == 200, takeover.text
    old_messages = {
        m["id"]
        for c in snapshot["conversations"]
        if c["reservationResourceId"] == STAY
        for m in c["messages"]
    }
    upload = await client.post(
        "/api/v1/uploads",
        headers=vendor,
        files={"file": ("tap.jpg", b"\xff\xd8\xfftest", "image/jpeg")},
    )
    assert upload.status_code == 201
    done = await client.post(
        f"{job_url}/done",
        headers=vendor,
        json={"note": "Tap replaced and tested.", "photos": [upload.json()["url"]]},
    )
    assert done.status_code == 200, done.text
    assert done.json()["status"] == "proven"
    await drain(services)

    reloaded = (await client.get("/api/v1/bootstrap")).json()
    reloaded_job = next(j for j in reloaded["jobs"] if j["ticketId"] == job["ticketId"])
    assert reloaded_job["rawStatus"] == "proven"
    [attachment] = [
        attachment for entry in reloaded_job["proofLogs"] for attachment in entry["attachments"]
    ]
    assert attachment["url"] == upload.json()["url"].replace("/uploads/", "/ui/media/")
    assert (await client.get(attachment["url"])).content == b"\xff\xd8\xfftest"
    assert (
        next(a for a in reloaded["ownerApprovals"] if a["id"] == approval["id"])["status"]
        == "approved"
    )
    [conversation] = [
        c
        for c in reloaded["conversations"]
        if c["id"] == sent.json()["guestMessage"]["conversationId"]
    ]
    updates = [
        m for m in conversation["messages"] if m["id"] not in old_messages and not m["isIncoming"]
    ]
    async with services.db.tx() as tx:
        [update] = await tx.all(
            tx.select(reply_drafts, reply_drafts.c.idem_key.like("repair-confirmation:%"))
        )
        assert any(c["name"] == "repair_work_proven" and c["passed"] for c in update["checks"])
        if human_takes_over:
            assert update["status"] == "suggested" and update["message_id"] is None
            assert not updates
        else:
            assert update["status"] == "sent"
            assert len(updates) == 1, updates
            assert "technician" in updates[0]["body"].lower()
            assert "?" in updates[0]["body"]
        stored_job = await tx.get(tickets, job["ticketId"])
        quote_record = stored_job["brief"]["quote"]
        assert quote_record["status"] == "approved"
        estimate_update = await tx.get(ticket_updates, quote_record["update_id"])
        assert estimate_update["kind"] == "estimate"
        assert estimate_update["body"]["cost_estimate_eur"] == 650
        assert stored_job["budget_ceiling_eur"] == 650
        assert any(p.get("urls") == [upload.json()["url"]] for p in stored_job["proof"])
        [need] = await tx.all(tx.select(needs, needs.c.case_id == int(case_id)))
        assert need["status"] == "open" and "vendor_done_proven" in need["proof_seen"]
        assert not await tx.all(tx.select(events, events.c.status == "failed"))
