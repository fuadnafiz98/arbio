"""Proof-backed assignment lessons through normal guest intake and ticket actions."""

import json
from datetime import timedelta
from pathlib import Path

import pytest

from app.db.models import (
    cases,
    messages,
    needs,
    planning_work,
    promises,
    reply_drafts,
    scheduled_tasks,
    tickets,
    vendors,
)
from app.events.worker import drain
from app.llm.types import ModelOutput
from app.operating_lessons.classification import lock_work_type
from app.operating_lessons.guest_reply import ground_lock_update
from app.operating_lessons.routing import LOCK_REVIEW
from app.playbooks.store import bodies
from app.ports.permission import OnShift, PermissionAnswer
from app.replies.brief import Brief, BriefPromise, Point
from app.routing.split import SplitNeed, SplitResult, read_message
from app.scheduler.loop import run_task
from app.tickets import service as ticket_service
from app.tools.guest import send_brief
from app.tools.registry import ToolCtx
from tests.conftest import ADMIN_GC, ADMIN_OPS, ADMIN_PM, actor, at

pytestmark = pytest.mark.anyio

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "six-milestones.json").read_text())
SOURCE = "rsv-03585cf0370c"
FRESH = "rsv-02979f46a940"
OTHER_PROPERTY = "rsv-c3c3c18f9dec"
OTHER_STAY = "rsv-198d6c3f0eda"
PM_TEAM = "property_management_de"
OPS_TEAM = "central_ops"
LESSONS = "/api/v1/operations/lessons"


async def _report(app_client, reservation_id: str, text: str):
    client, services = app_client
    guest = actor("guest", reservation_ids=[reservation_id])
    response = await client.post("/api/v1/guest/messages", headers=guest, json={"text": text})
    assert response.status_code == 202, response.text
    await drain(services)
    async with services.db.tx() as tx:
        row = await tx.first(
            tx.select(
                tickets, tickets.c.kind == LOCK_REVIEW, tickets.c.reservation_id == reservation_id
            ).order_by(tickets.c.id.desc())
        )
        assert row is not None, response.text
    current = await client.get(
        f"/api/v1/tickets/{row['id']}/assignment-correction", headers=ADMIN_OPS
    )
    assert current.status_code == 200, current.text
    return row, current.json()


async def _post(client, path, *, headers=ADMIN_OPS, body=None, status=200):
    response = await client.post(path, headers=headers, json=body)
    assert response.status_code == status, response.text
    return response.json()


def _ticket_url(ticket, action):
    return f"/api/v1/tickets/{ticket['id']}/{action}"


async def _correct(
    client,
    ticket,
    scope,
    *,
    status=200,
    headers=ADMIN_OPS,
    owner_ref=PM_TEAM,
    reason="Confirm local lock coverage",
):
    return await _post(
        client,
        _ticket_url(ticket, "assignment-correction"),
        body={"scope": scope, "reason": reason, "owner_ref": owner_ref},
        status=status,
        headers=headers,
    )


async def _accept_and_complete(client, ticket, *, headers=ADMIN_PM):
    await _post(client, _ticket_url(ticket, "accept"), headers=headers)
    done = await _post(
        client,
        _ticket_url(ticket, "done"),
        headers=headers,
        body={
            "note": "Checked the lock with the guest present. The latch holds under repeated tests."
        },
    )
    assert done["status"] == "proven"


async def test_property_lesson_replays_and_only_changes_later_in_scope_assignment(app_client):
    client, services = app_client
    source, assignment = await _report(app_client, SOURCE, FIXTURE["initial_report"])
    assert (assignment["work_type"], assignment["owner_ref"], assignment["status"]) == (
        "interior_lock",
        OPS_TEAM,
        "on_hold",
    )
    async with services.db.tx() as tx:
        topics = await tx.scalars(
            tx.select_cols(needs, needs.c.hypothesis).where(needs.c.case_id == source["case_id"])
        )
        plumbing = await tx.one(
            tx.select(
                tickets, tickets.c.case_id == source["case_id"], tickets.c.trade == "plumbing"
            )
        )
        clean = await tx.one(
            tx.select(
                tickets,
                tickets.c.reservation_id == SOURCE,
                tickets.c.trade == "cleaning",
                tickets.c.title.ilike("departure clean%"),
            )
        )
        clean_work = await tx.get(planning_work, clean["id"])
        assert await tx.get(planning_work, plumbing["id"]) is None
    assert {"toilet_overflow", "interior_lock"} <= set(topics)
    assert plumbing["kind"] == "quote_request" and plumbing["planned_at"] is None
    assert clean["depends_on"] == [plumbing["id"]]
    assert clean_work["reason_code"] == "waiting_on_dependency"

    await _correct(client, source, "property", status=403, headers=ADMIN_GC)
    bypass = await _post(
        client,
        _ticket_url(source, "reassign"),
        body={"owner_type": "team", "owner_ref": PM_TEAM, "reason": "Use this team"},
        status=409,
    )
    assert bypass["error"]["code"] == "assignment_correction_required"
    correction = await _correct(client, source, "property")
    assert correction["correction"]["before"]["team"] == OPS_TEAM
    assert correction["owner_ref"] == PM_TEAM
    assert (await _correct(client, source, "property"))["correction"]["id"] == correction[
        "correction"
    ]["id"]
    await _post(
        client,
        _ticket_url(source, "done"),
        headers=ADMIN_PM,
        status=409,
        body={"note": "Trying to complete before accepting"},
    )
    assert (await _post(client, f"{LESSONS}/review"))["items"] == []
    await _accept_and_complete(client, source)
    [lesson] = (await _post(client, f"{LESSONS}/review"))["items"]
    assert lesson["status"] == "pending"
    assert lesson["source_ticket_id"] == source["id"]
    assert lesson["source_case_id"] == source["case_id"]
    assert lesson["source_event_id"]
    assert lesson["evidence"]["proof_kind"] == "staff_note"
    assert lesson["replay"]["before"]["team"] == OPS_TEAM
    assert lesson["replay"]["after"]["team"] == PM_TEAM
    assert (await _post(client, f"{LESSONS}/review"))["items"] == []

    previous, previous_assignment = await _report(app_client, FRESH, FIXTURE["later_same_property"])
    assert previous_assignment["owner_ref"] == OPS_TEAM
    assert previous_assignment["decision"]["lesson_id"] is None
    replay = await _post(
        client, f"{LESSONS}/{lesson['id']}/replay", body={"ticket_id": previous["id"]}
    )
    assert replay["matched"]
    assert replay["before"]["team"] == OPS_TEAM and replay["after"]["team"] == PM_TEAM
    await _post(client, f"{LESSONS}/{lesson['id']}/approve", headers=ADMIN_GC, status=403)
    approved = await _post(client, f"{LESSONS}/{lesson['id']}/approve")
    assert approved["status"] == "approved" and approved["approved_by"]
    async with services.db.tx() as tx:
        unchanged = await tx.get(tickets, previous["id"])
        assert unchanged["owner_ref"] == OPS_TEAM
        await tx.set(cases, previous["case_id"], status="closed")

    fresh, fresh_assignment = await _report(app_client, FRESH, FIXTURE["later_same_property"])
    assert fresh["case_id"] != previous["case_id"]
    assert fresh_assignment["owner_ref"] == PM_TEAM
    assert fresh_assignment["status"] == "open"
    assert fresh_assignment["decision"]["lesson_id"] == lesson["id"]
    assert fresh_assignment["decision"]["source_ticket_id"] == source["id"]
    assert fresh_assignment["decision"]["coverage"]["on_shift"]
    assert fresh["planned_at"] is None

    for reservation_id, report, expected_type in (
        (OTHER_PROPERTY, FIXTURE["later_other_property"], "interior_lock"),
        (OTHER_STAY, FIXTURE["different_work_same_property"], "exterior_lock"),
    ):
        ticket, outside = await _report(app_client, reservation_id, report)
        assert (outside["work_type"], outside["owner_ref"], outside["status"]) == (
            expected_type,
            OPS_TEAM,
            "on_hold",
        )
        assert outside["decision"]["lesson_id"] is None
        replay = await _post(
            client, f"{LESSONS}/{lesson['id']}/replay", body={"ticket_id": ticket["id"]}
        )
        assert not replay["matched"] and replay["before"] == replay["after"]

    services.clock.set(at("2026-11-30T00:30:00+01:00"))
    async with services.db.tx() as tx:
        await tx.set(cases, fresh["case_id"], status="closed")
    held, off_shift = await _report(app_client, FRESH, FIXTURE["later_same_property"])
    assert off_shift["status"] == "on_hold" and off_shift["owner_ref"] == OPS_TEAM
    assert off_shift["decision"]["source_ticket_id"] == source["id"]
    assert off_shift["decision"]["coverage"]["on_shift"] == []
    assert off_shift["decision"]["coverage"]["next_available_at"]

    services.clock.set(at("2026-11-30T10:00:00+01:00"))
    reopened, _ = await _report(app_client, SOURCE, "The bathroom door latch is still jammed.")
    assert reopened["id"] == source["id"] and reopened["status"] == "accepted"
    assert reopened["proof"] == []
    async with services.db.tx() as tx:
        await tx.set(cases, held["case_id"], status="closed")
    _, invalidated = await _report(app_client, FRESH, FIXTURE["later_same_property"])
    assert invalidated["owner_ref"] == OPS_TEAM and invalidated["status"] == "on_hold"
    overview = (await client.get(LESSONS, headers=ADMIN_OPS)).json()
    assert "proof" in overview["items"][0]["blocked_reason"]


async def test_once_correction_cannot_teach_and_nightly_rejection_is_durable(app_client):
    client, services = app_client
    once, _ = await _report(app_client, FRESH, FIXTURE["later_same_property"])
    first = await _correct(client, once, "once")
    await _post(client, _ticket_url(once, "accept"), headers=ADMIN_PM)
    declined = await _post(
        client, _ticket_url(once, "decline"), headers=ADMIN_PM, body={"reason": "Coverage ended"}
    )
    assert declined["status"] == "on_hold"
    reassigned = await _correct(client, once, "once")
    assert reassigned["status"] == "open"
    assert reassigned["correction"]["id"] != first["correction"]["id"]
    repeat = await _correct(client, once, "once")
    assert repeat["correction"]["id"] == reassigned["correction"]["id"]
    await _accept_and_complete(client, once)
    assert (await _post(client, f"{LESSONS}/review"))["items"] == []

    source, _ = await _report(app_client, SOURCE, "The bedroom door latch is jammed.")
    corrected = await _correct(
        client, source, "property", reason="The door code is 8730142. Ask the local team to review."
    )
    handle = f"{{{{cred:{SOURCE}:door_code}}}}"
    assert "8730142" not in corrected["correction"]["reason"]
    assert handle in corrected["correction"]["reason"]
    await _accept_and_complete(client, source)
    async with services.db.tx() as tx:
        task = await tx.first(
            tx.select(scheduled_tasks, scheduled_tasks.c.handler == "operating_lesson_review")
        )
    assert task["schedule_value"] == "0 2 * * *"
    await run_task(services, task)
    response = await client.get(LESSONS, headers=ADMIN_OPS)
    assert response.status_code == 200, response.text
    overview = response.json()
    assert overview["latest_run"]["trigger"] == "nightly"
    [lesson] = overview["items"]
    assert lesson["source_ticket_id"] == source["id"] and lesson["replay"]["matched"]
    assert handle in lesson["reason"] and "8730142" not in lesson["reason"]

    replay_url = f"{LESSONS}/{lesson['id']}/replay"
    assert (await _post(client, replay_url))["ticket_id"] == source["id"]
    assert (await _post(client, replay_url, body={"ticket_id": source["id"]}))[
        "ticket_id"
    ] == source["id"]
    for invalid_id in (0, -1, 2**63, True):
        response = await _post(client, replay_url, body={"ticket_id": invalid_id}, status=422)
        assert response["error"]["code"] == "invalid_body"
    for invalid_id in (0, -1, 2**63):
        for action in ("approve", "reject", "replay"):
            await _post(client, f"{LESSONS}/{invalid_id}/{action}", status=422)
        bad_ticket_path = f"/api/v1/tickets/{invalid_id}/assignment-correction"
        assert (await client.get(bad_ticket_path, headers=ADMIN_OPS)).status_code == 422
        await _post(
            client, bad_ticket_path, body={"owner_ref": PM_TEAM, "reason": "Test guard"}, status=422
        )

    declined = await _post(
        client,
        f"{LESSONS}/{lesson['id']}/reject",
        body={"reason": "Keep this local. The door code is 9810654."},
    )
    assert declined["status"] == "rejected"
    assert handle in declined["rejection_reason"] and "9810654" not in declined["rejection_reason"]
    await _post(client, f"{LESSONS}/{lesson['id']}/approve", status=409)
    assert (await _post(client, f"{LESSONS}/review"))["items"] == []
    report, assignment = await _report(
        app_client, OTHER_STAY, "The inside bedroom door will not lock."
    )
    assert assignment["property_id"] == lesson["property_id"]
    assert assignment["owner_ref"] == OPS_TEAM
    assert assignment["decision"]["lesson_id"] is None
    assert report["case_id"] != source["case_id"]


def test_lock_classification_keeps_scope_explicit():
    assert lock_work_type("The front door latch is jammed.") == "exterior_lock"
    assert lock_work_type("The door latch is jammed.") == "unknown_lock"
    assert lock_work_type("The bedroom deadbolt is loose.") == "interior_lock"
    assert lock_work_type("The shower is cold and the bathroom door lock works.") is None
    assert lock_work_type("The keypad code does not work.") is None
    assert lock_work_type("The bathroom cabinet latch is loose.") is None


async def test_model_interior_label_needs_literal_matching_lock_evidence(app_client, monkeypatch):
    _, services = app_client
    text = "We used the bathroom. The front door latch is jammed. Can we recycle glass?"
    response = SplitResult(
        language="en",
        flags=[],
        needs=[
            SplitNeed(
                situation_type="something_broken",
                summary="Interior latch does not work",
                thing="interior_lock",
                source_excerpt="We used the bathroom.",
            ),
            SplitNeed(situation_type="default_unknown", summary="Can we recycle glass?"),
        ],
    )

    async def model(*args, **kwargs):
        return ModelOutput(None, [], "test-model", 1, data=response)

    monkeypatch.setattr(services.llm, "ask", model)
    async with services.db.tx() as tx:
        playbooks = await bodies(tx)
    outcome = await read_message(services, text, playbooks)
    assert outcome.drafts[0].thing == "unknown_lock"
    assert outcome.drafts[1].summary == "Can we recycle glass?"


async def test_contradictory_completed_property_work_suspends_older_route(app_client, monkeypatch):
    client, services = app_client
    alternative = "property_response_berlin"
    check_policy = services.permission.check
    read_roster = services.permission.on_shift

    async def check(actor_data, action, resource, context):
        if action == "assignment:coverage" and resource.get("team") == alternative:
            return PermissionAnswer(decision="allow")
        return await check_policy(actor_data, action, resource, context)

    async def roster(team):
        if team == alternative:
            return [OnShift(sub="lead-berlin", name="Shift lead")], None
        return await read_roster(team)

    monkeypatch.setattr(services.permission, "check", check)
    monkeypatch.setattr(services.permission, "on_shift", roster)
    first, _ = await _report(app_client, SOURCE, "The bedroom latch on the door is jammed.")
    await _correct(client, first, "property")
    await _accept_and_complete(client, first)
    [lesson] = (await _post(client, f"{LESSONS}/review"))["items"]
    await _post(client, f"{LESSONS}/{lesson['id']}/approve")

    second, _ = await _report(app_client, FRESH, "The bathroom door lock is loose.")
    await _correct(client, second, "property", owner_ref=alternative)
    await _accept_and_complete(
        client, second, headers=actor("admin", "lead-berlin", team=alternative)
    )
    _, third = await _report(app_client, OTHER_STAY, "The bedroom door will not lock.")
    assert third["owner_ref"] == OPS_TEAM and third["status"] == "on_hold"
    assert "different team" in third["decision"]["reason"]
    assert third["decision"]["lesson_id"] == lesson["id"]

    [replacement] = (await _post(client, f"{LESSONS}/review"))["items"]
    approved = await _post(client, f"{LESSONS}/{replacement['id']}/approve")
    assert approved["owner_ref"] == alternative
    overview = (await client.get(LESSONS, headers=ADMIN_OPS)).json()
    assert [row["status"] for row in overview["items"]] == ["approved", "superseded"]


async def test_guest_update_replaces_unfounded_estimate_with_actual_lock_handover(app_client):
    _, services = app_client
    handover, _ = await _report(app_client, FRESH, FIXTURE["later_same_property"])
    due = services.now() + timedelta(hours=1)
    false_vendor = "Arbio Field Ops Berlin"
    async with services.db.tx() as tx:
        case = await tx.get(cases, handover["case_id"])
        ctx = ToolCtx(services=services, session={"id": 0}, case=case)
        brief = Brief(
            language="en-GB",
            need_ids=[handover["need_id"]],
            points=[
                Point(
                    key="repair_estimate_requested",
                    need_id=handover["need_id"],
                    params={"who": false_vendor},
                ),
                Point(key="next_update", params={"at": due.isoformat()}),
            ],
            promises=[BriefPromise(text="Send an update on the lock estimate", due_at=due)],
            next_update_at=due,
        )
        output = await send_brief(ctx, tx, brief, idem_key="test-lock-reply-proof")
        saved = await tx.get(reply_drafts, output["draft_id"])
        outbound = await tx.get(messages, output["message_id"])
        pending = await tx.one(
            tx.select(promises, promises.c.source_ref == f"message:{outbound['id']}")
        )

    assert output["status"] == "sent"
    assert "We sent the lock report to our team for review." in outbound["text"]
    assert "estimate" not in outbound["text"] and false_vendor not in outbound["text"]
    assert {(item["key"], item["source"]) for item in saved["brief"]["points"]} >= {
        ("lock_review_pending", f"ticket:{handover['id']}")
    }
    assert pending["text"] == "Send an update about the lock problem" and pending["due_at"] == due


async def test_lock_grounding_preserves_recorded_work_and_mixed_plumbing_estimate(app_client):
    _, services = app_client
    handover, _ = await _report(app_client, SOURCE, FIXTURE["initial_report"])
    case_id = handover["case_id"]
    lock_need_id = handover["need_id"]
    async with services.db.tx() as tx:
        case = await tx.get(cases, case_id)
        estimate = await tx.one(
            tx.select(tickets, tickets.c.case_id == case_id, tickets.c.kind == "quote_request")
        )
        vendor = await tx.get(vendors, int(estimate["owner_ref"]))
        plumbing_point = Point(
            key="repair_estimate_requested",
            need_id=estimate["need_id"],
            params={"who": vendor["name"]},
        )
        ungrounded_lock_point = plumbing_point.model_copy(update={"need_id": lock_need_id})
        mixed = Brief(points=[plumbing_point, ungrounded_lock_point])
        grounded = await ground_lock_update(tx, case, mixed)
        assert grounded.points[0] == plumbing_point
        assert [item.key for item in grounded.points] == [
            "repair_estimate_requested",
            "lock_review_pending",
        ]

        when = services.now() + timedelta(hours=3)
        visit, _ = await ticket_service.create(
            tx,
            services,
            type="job",
            title="Accepted lock repair",
            owner_type="vendor",
            owner_ref=str(vendor["id"]),
            need_id=lock_need_id,
            case_id=case_id,
            unit_id=case["unit_id"],
            planned_at=when,
            status="accepted",
            proof_type="staff_note",
        )
        booking = Brief(
            points=[
                Point(
                    key="vendor_booked",
                    need_id=lock_need_id,
                    params={"who": vendor["name"], "what": "the lock", "when": when.isoformat()},
                )
            ],
        )
        assert await ground_lock_update(tx, case, booking) == booking

        await tx.set(
            tickets,
            visit["id"],
            status="proven",
            proof=[{"kind": "staff_note", "by_role": "vendor", "note": "Tested the fitted latch."}],
        )
        completion = Brief(points=[Point(key="vendor_completed", need_id=lock_need_id)])
        assert await ground_lock_update(tx, case, completion) == completion
