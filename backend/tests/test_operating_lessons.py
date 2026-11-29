"""Proof-backed assignment lessons through normal guest intake and ticket actions."""

import json
from datetime import timedelta
from pathlib import Path

import pytest

from app.db.models import (
    assignment_corrections,
    cases,
    feedback,
    messages,
    needs,
    operating_lessons,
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
from app.operating_lessons.guest_reply import ground_assignment_update
from app.operating_lessons.identity import (
    AssignmentProposal,
    ground_assignment,
    may_need_classification,
)
from app.operating_lessons.routing import LOCK_REVIEW, WORK_REVIEW
from app.playbooks.store import bodies
from app.ports.permission import OnShift, PermissionAnswer
from app.replies.brief import Brief, BriefPromise, Point
from app.routing.split import AssignmentMatch, SplitNeed, SplitResult, read_message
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


async def _report(app_client, reservation_id: str, text: str, *, kind=LOCK_REVIEW, work_type=None):
    client, services = app_client
    guest = actor("guest", reservation_ids=[reservation_id])
    response = await client.post("/api/v1/guest/messages", headers=guest, json={"text": text})
    assert response.status_code == 202, response.text
    await drain(services)
    async with services.db.tx() as tx:
        query = tx.select(
            tickets, tickets.c.kind == kind, tickets.c.reservation_id == reservation_id
        )
        if work_type:
            query = query.where(
                tickets.c.brief["assignment_route"]["work_type"].astext == work_type
            )
        row = await tx.first(query.order_by(tickets.c.id.desc()))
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
    services.settings.assignment_lesson_demo = True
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
    services.settings.assignment_lesson_demo = True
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
    pending_proof = (await client.get(LESSONS, headers=ADMIN_OPS)).json()["items"][0]
    assert "corrected this automatic assignment" in pending_proof["blocked_reason"]
    assert pending_proof["confidence"]["supporting_stays"] == 0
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
        grounded = await ground_assignment_update(tx, case, mixed)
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
        assert await ground_assignment_update(tx, case, booking) == booking

        await tx.set(
            tickets,
            visit["id"],
            status="proven",
            proof=[{"kind": "staff_note", "by_role": "vendor", "note": "Tested the fitted latch."}],
        )
        completion = Brief(points=[Point(key="vendor_completed", need_id=lock_need_id)])
        assert await ground_assignment_update(tx, case, completion) == completion


PROJECTOR_KEY = "work:repair:projector"
PROJECTOR_REPORT = "The projector switches off every five minutes."
PROJECTOR_PARAPHRASE = "Our projector keeps going dark during presentations."


def _proposal(sentence, subject, issue, *, intent="repair", known=()):
    return AssignmentProposal(
        subject=subject,
        intent=intent,
        source_excerpt=sentence,
        subject_excerpt=subject,
        issue_excerpt=issue,
        matching_keys=list(known),
    )


def test_work_identity_abstains_on_wrong_subject_ambiguity_and_hypotheticals():
    known = frozenset({PROJECTOR_KEY, "work:inspect:projector"})
    positive = _proposal(
        PROJECTOR_PARAPHRASE, "projector", "keeps going dark", known=[PROJECTOR_KEY]
    )
    identity = ground_assignment(positive, PROJECTOR_PARAPHRASE, known)
    assert identity["work_type"] == PROJECTOR_KEY and identity["matched"]
    unrelated = _proposal(
        "The blinds do not close.", "projector", "do not close", known=[PROJECTOR_KEY]
    )
    unrelated.subject_excerpt = "blinds"
    assert ground_assignment(unrelated, unrelated.source_excerpt, known) is None
    substring = _proposal("The fancy blinds do not close.", "fan", "do not close")
    assert ground_assignment(substring, substring.source_excerpt, frozenset()) is None
    ambiguous = positive.model_copy(update={"matching_keys": sorted(known)})
    assert ground_assignment(ambiguous, PROJECTOR_PARAPHRASE, known) is None
    unbound = positive.model_copy(update={"matching_keys": []})
    assert ground_assignment(unbound, PROJECTOR_PARAPHRASE, known) is None
    hypothetical = positive.model_copy(
        update={"source_excerpt": "our projector keeps going dark during presentations"}
    )
    assert (
        ground_assignment(
            hypothetical, "What if our projector keeps going dark during presentations?", known
        )
        is None
    )
    clock = _proposal("The ceiling clock falls behind overnight.", "ceiling clock", "falls behind")
    assert ground_assignment(clock, clock.source_excerpt, frozenset())
    shelf = _proposal("Das Regal kippt beim Öffnen.", "Regal", "kippt beim Öffnen")
    assert ground_assignment(shelf, shelf.source_excerpt, frozenset())
    conditional = shelf.model_copy(update={"source_excerpt": "das Regal kippt beim Öffnen"})
    assert not ground_assignment(
        conditional, "Falls das Regal kippt beim Öffnen, was dann?", frozenset()
    )
    assert not may_need_classification("Thank you for the update.")
    assert not may_need_classification("That is good to know.")


async def test_normal_reassign_teaches_a_new_scope_and_matches_a_paraphrase(
    app_client, monkeypatch
):
    client, services = app_client
    services.settings.assignment_lesson_demo = True
    original = services.llm.ask
    verified = []

    async def model(tier, prompt, **kwargs):
        purpose = kwargs.get("purpose")
        text = prompt.turns[0].text
        if purpose == "assignment_match" and PROJECTOR_PARAPHRASE in text:
            proposal = _proposal(
                PROJECTOR_PARAPHRASE, "projector", "keeps going dark", known=[PROJECTOR_KEY]
            )
            verified.append(proposal)
            return ModelOutput(None, [], "test-model", 1, data=AssignmentMatch(assignment=proposal))
        if purpose != "split":
            return await original(tier, prompt, **kwargs)
        if PROJECTOR_PARAPHRASE in text:
            sentence, issue = PROJECTOR_PARAPHRASE, "keeps going dark"
        elif PROJECTOR_REPORT in text:
            sentence, issue = PROJECTOR_REPORT, "switches off every five minutes"
        else:
            return await original(tier, prompt, **kwargs)
        known = [PROJECTOR_KEY] if PROJECTOR_KEY in prompt.system else []
        proposal = None if known else _proposal(sentence, "projector", issue)
        response = SplitResult(
            language="en",
            flags=[],
            needs=[
                SplitNeed(summary=sentence, situation_type="default_unknown", assignment=proposal)
            ],
        )
        return ModelOutput(None, [], "test-model", 1, data=response)

    monkeypatch.setattr(services.llm, "ask", model)
    source, before = await _report(app_client, SOURCE, PROJECTOR_REPORT, kind=WORK_REVIEW)
    assert before["work_type"] == PROJECTOR_KEY and before["can_teach_property"]
    assert before["source_excerpt"] == PROJECTOR_REPORT
    assert before["owner_ref"] == OPS_TEAM and before["status"] == "on_hold"
    assert {PM_TEAM, "guest_comm_de_at"} <= {team["team"] for team in before["eligible_teams"]}
    async with services.db.tx() as tx:
        need = await tx.get(needs, source["need_id"])
        assert need["lane"] == "open" and need["hypothesis"] is None
    case_url = f"/api/v1/cases/{source['case_id']}"
    case_detail = (await client.get(case_url, headers=ADMIN_OPS)).json()
    assert case_detail["needs"][0]["assignment_source_text"] == PROJECTOR_REPORT
    classification = {
        "need_id": source["need_id"],
        "subject": "projector",
        "intent": "inspect",
        "source_excerpt": PROJECTOR_REPORT,
        "subject_excerpt": "projector",
        "issue_excerpt": "switches off",
    }
    classified = await _post(client, f"{case_url}/assignment-classification", body=classification)
    assert (
        classified["ticket_id"] == source["id"]
        and classified["work_type"] == "work:inspect:projector"
    )
    await _post(
        client, f"{case_url}/assignment-classification", body={**classification, "intent": "repair"}
    )
    detail = (await client.get(f"/api/v1/tickets/{source['id']}", headers=ADMIN_OPS)).json()
    [first_classification, second_classification] = [
        update["body"] for update in detail["updates"] if update["kind"] == "assignment_classified"
    ]
    assert first_classification["previous_work_type"] == PROJECTOR_KEY
    assert second_classification["previous_work_type"] == "work:inspect:projector"

    url = _ticket_url(source, "reassign")
    change = {
        "owner_type": "team",
        "owner_ref": PM_TEAM,
        "scope": "property",
        "reason": "Local Property Management can confirm and coordinate the projector report.",
    }
    await _post(client, url, headers=ADMIN_GC, body=change, status=403)
    await _post(client, url, body={**change, "owner_type": "vendor"}, status=422)
    await _post(client, url, body={**change, "owner_ref": "finops"}, status=409)
    assignment = (await _post(client, url, body=change))["assignment"]
    assert assignment["owner_ref"] == PM_TEAM
    assert assignment["correction"]["before"]["team"] == OPS_TEAM
    assert assignment["correction"]["scope"] == "property"
    await _post(client, f"{case_url}/assignment-classification", body=classification, status=409)
    retry = (await _post(client, url, body=change))["assignment"]
    assert retry["correction"]["id"] == assignment["correction"]["id"]
    await _post(
        client,
        _ticket_url(source, "done"),
        headers=ADMIN_PM,
        body={"note": "I checked the report."},
        status=409,
    )
    assert (await _post(client, f"{LESSONS}/review"))["items"] == []
    await _post(client, _ticket_url(source, "accept"), headers=ADMIN_GC, status=403)
    await _post(client, _ticket_url(source, "accept"), headers=ADMIN_PM)
    await _post(
        client,
        _ticket_url(source, "done"),
        headers=ADMIN_GC,
        body={"note": "I checked the report."},
        status=403,
    )
    result = await _post(
        client,
        _ticket_url(source, "done"),
        headers=ADMIN_PM,
        body={"note": "Confirmed the symptoms and arranged a loan projector."},
    )
    assert result["status"] == "proven"
    [candidate] = (await _post(client, f"{LESSONS}/review"))["items"]
    assert candidate["status"] == "pending"
    assert candidate["source_ticket_id"] == source["id"] and candidate["source_event_id"]
    assert candidate["replay"]["before"]["team"] == OPS_TEAM
    assert candidate["replay"]["after"]["team"] == PM_TEAM
    async with services.db.tx() as tx:
        unrelated, _ = await ticket_service.create(
            tx,
            services,
            type="handover",
            title="Unrelated work",
            owner_type="team",
            owner_ref=OPS_TEAM,
        )
        for index in range(51):
            key = f"work:clean:fixture-{chr(97 + index // 26)}{chr(97 + index % 26)}"
            correction = await tx.insert(
                assignment_corrections,
                {
                    "ticket_id": unrelated["id"],
                    "case_id": source["case_id"],
                    "property_id": before["property_id"],
                    "work_type": key,
                    "scope": "property",
                    "owner_ref": PM_TEAM,
                    "reason": "Unrelated earlier work",
                    "actor_sub": "test",
                    "actor_name": "Test",
                    "before": candidate["replay"]["before"],
                    "assigned_at": services.now(),
                },
            )
            await tx.insert(
                operating_lessons,
                {
                    "review_run_id": candidate["review_run_id"],
                    "correction_id": correction["id"],
                    "source_ticket_id": unrelated["id"],
                    "source_case_id": source["case_id"],
                    "property_id": before["property_id"],
                    "work_type": key,
                    "owner_ref": PM_TEAM,
                    "reason": "Unrelated earlier work",
                    "evidence": {},
                    "created_at": services.now(),
                },
            )

    previous, pending = await _report(app_client, FRESH, PROJECTOR_PARAPHRASE, kind=WORK_REVIEW)
    assert pending["owner_ref"] == OPS_TEAM and pending["decision"]["lesson_id"] is None
    await _post(client, f"{LESSONS}/{candidate['id']}/approve")
    async with services.db.tx() as tx:
        assert (await tx.get(tickets, previous["id"]))["owner_ref"] == OPS_TEAM
        await tx.set(cases, previous["case_id"], status="closed")
    learned, routed = await _report(app_client, FRESH, PROJECTOR_PARAPHRASE, kind=WORK_REVIEW)
    assert learned["case_id"] != previous["case_id"]
    assert routed["owner_ref"] == PM_TEAM and routed["status"] == "open"
    assert routed["decision"]["lesson_id"] == candidate["id"]
    assert routed["decision"]["source_ticket_id"] == source["id"]
    assert verified
    assert routed["decision"]["coverage"]["on_shift"]
    assert learned["planned_at"] is None
    _, other_property = await _report(
        app_client, OTHER_PROPERTY, PROJECTOR_PARAPHRASE, kind=WORK_REVIEW
    )
    assert other_property["property_id"] != routed["property_id"]
    assert other_property["owner_ref"] == OPS_TEAM
    assert other_property["decision"]["lesson_id"] is None
    services.clock.set(at("2026-11-30T00:30:00+01:00"))
    async with services.db.tx() as tx:
        await tx.set(cases, learned["case_id"], status="closed")
    _, off_shift = await _report(app_client, FRESH, PROJECTOR_PARAPHRASE, kind=WORK_REVIEW)
    assert off_shift["owner_ref"] == OPS_TEAM and off_shift["status"] == "on_hold"
    assert off_shift["decision"]["lesson_id"] == candidate["id"]
    assert off_shift["decision"]["coverage"]["on_shift"] == []


async def test_human_classifies_the_original_missed_issue_in_place(app_client):
    client, services = app_client
    sentence = "The projection screen will not roll down."
    guest = actor("guest", reservation_ids=[SOURCE])
    await _post(
        client, "/api/v1/guest/messages", headers=guest, body={"text": sentence}, status=202
    )
    await drain(services)
    async with services.db.tx() as tx:
        case = await tx.first(
            tx.select(cases, cases.c.reservation_id == SOURCE).order_by(cases.c.id.desc())
        )
        need = await tx.one(tx.select(needs, needs.c.case_id == case["id"]))
        original = await tx.one(tx.select(tickets, tickets.c.need_id == need["id"]))
        assert original["kind"] is None and need["assignment_identity"] is None
    case_url = f"/api/v1/cases/{case['id']}"
    detail = (await client.get(case_url, headers=ADMIN_OPS)).json()
    assert detail["needs"][0]["assignment_source_text"] == sentence
    payload = {
        "need_id": need["id"],
        "subject": "projection screen",
        "intent": "repair",
        "source_excerpt": sentence,
        "subject_excerpt": "projection screen",
        "issue_excerpt": "will not roll down",
    }
    url = f"{case_url}/assignment-classification"
    await _post(client, url, headers=ADMIN_GC, body=payload, status=403)
    await _post(client, url, body={**payload, "subject": "rotating door"}, status=422)
    assignment = await _post(client, url, body=payload)
    assert assignment["ticket_id"] == original["id"]
    assert assignment["work_type"] == "work:repair:projection-screen"
    assert assignment["source_excerpt"] == sentence and assignment["decision"]["lesson_id"] is None
    assert assignment["owner_ref"] == original["owner_ref"]
    assert (await _post(client, url, body=payload))["ticket_id"] == original["id"]
    detail = (await client.get(case_url, headers=ADMIN_OPS)).json()
    assert detail["needs"][0]["assignment_source_text"] is None
    moves = await _post(
        client,
        _ticket_url(original, "reassign"),
        body={
            "owner_type": "team",
            "owner_ref": PM_TEAM,
            "reason": "Local staff can check the screen.",
        },
    )
    assert moves["assignment"]["correction"]["scope"] == "once"
    await _post(client, _ticket_url(original, "accept"), headers=ADMIN_PM)
    await _post(
        client,
        _ticket_url(original, "done"),
        headers=ADMIN_PM,
        body={"note": "Confirmed the screen could not roll down and organized an alternative."},
    )
    assert (await _post(client, f"{LESSONS}/review"))["items"] == []


async def test_generic_dishwasher_assignment_preserves_the_specialist_quote(
    app_client, monkeypatch
):
    client, services = app_client
    sentence = "The dishwasher stops mid-cycle and leaves the dishes dirty."
    original = services.llm.ask
    include_identity = True

    async def model(tier, prompt, **kwargs):
        if kwargs.get("purpose") == "split" and sentence in prompt.turns[0].text:
            response = SplitResult(
                language="en",
                flags=[],
                needs=[
                    SplitNeed(
                        summary=sentence,
                        situation_type="something_broken",
                        thing="dishwasher",
                        assignment=(
                            _proposal(sentence, "dishwasher", "stops mid-cycle")
                            if include_identity
                            else None
                        ),
                    )
                ],
            )
            return ModelOutput(None, [], "test-model", 1, data=response)
        return await original(tier, prompt, **kwargs)

    monkeypatch.setattr(services.llm, "ask", model)
    source, assignment = await _report(app_client, SOURCE, sentence, kind=WORK_REVIEW)
    assert assignment["work_type"] == "work:repair:dishwasher"
    async with services.db.tx() as tx:
        quote = await tx.one(
            tx.select(
                tickets,
                tickets.c.need_id == source["need_id"],
                tickets.c.kind == "quote_request",
            )
        )
        assert quote["trade"] == "appliance" and quote["planned_at"] is None
    await _post(
        client,
        _ticket_url(source, "reassign"),
        body={
            "owner_type": "team",
            "owner_ref": PM_TEAM,
            "reason": "Coordinate the appliance report.",
        },
    )
    async with services.db.tx() as tx:
        quote_after = await tx.get(tickets, quote["id"])
        assert quote_after["planned_at"] is None and quote_after["owner_ref"] == quote["owner_ref"]

    guest = actor("guest", reservation_ids=[FRESH])
    include_identity = False
    await _post(
        client, "/api/v1/guest/messages", headers=guest, body={"text": sentence}, status=202
    )
    await drain(services)
    include_identity = True
    services.clock.set(services.now() + timedelta(minutes=2))
    await _post(
        client, "/api/v1/guest/messages", headers=guest, body={"text": sentence}, status=202
    )
    await drain(services)
    async with services.db.tx() as tx:
        fresh_case = await tx.first(
            tx.select(cases, cases.c.reservation_id == FRESH).order_by(cases.c.id.desc())
        )
        existing_need = await tx.one(tx.select(needs, needs.c.case_id == fresh_case["id"]))
        assert existing_need["assignment_identity"] is None
        assert (
            await tx.count(
                tickets, tickets.c.need_id == existing_need["id"], tickets.c.kind == WORK_REVIEW
            )
            == 0
        )


async def test_open_case_retains_distinct_unclassified_reports_without_opening_work(app_client):
    client, services = app_client
    lock, _ = await _report(app_client, SOURCE, "The bedroom door latch is jammed.")
    first = "The projection screen will not roll down."
    second = "The shelf shudders each time we lean against it."
    guest = actor("guest", reservation_ids=[SOURCE])
    for message in (first, "Any updates on the repair?", "Thank you for the update.", second):
        await _post(
            client, "/api/v1/guest/messages", headers=guest, body={"text": message}, status=202
        )
        await drain(services)
    list_url = "/api/v1/operations/unclassified-reports"
    overview = await client.get(list_url, headers=ADMIN_OPS)
    assert overview.status_code == 200, overview.text
    reports = overview.json()["items"]
    assert [row["summary"] for row in reports] == [second, first]
    assert {row["case_id"] for row in reports} == {lock["case_id"]}
    case_url = f"/api/v1/cases/{lock['case_id']}"
    detail = (await client.get(case_url, headers=ADMIN_OPS)).json()
    awaiting = {
        item["id"]: item for item in detail["needs"] if item["status"] == "awaiting_classification"
    }
    target = awaiting[reports[1]["need_id"]]
    assert target["waiting_on"] == "assignment_classification"
    assert target["assignment_source_text"] == first
    async with services.db.tx() as tx:
        assert await tx.count(tickets, tickets.c.need_id.in_(awaiting)) == 0
    result = await _post(
        client,
        f"{case_url}/assignment-classification",
        body={
            "need_id": target["id"],
            "subject": "projection screen",
            "intent": "repair",
            "source_excerpt": first,
            "subject_excerpt": "projection screen",
            "issue_excerpt": "will not roll down",
        },
    )
    assert result["status"] == "on_hold" and result["owner_ref"] == OPS_TEAM
    async with services.db.tx() as tx:
        opened = await tx.get(needs, target["id"])
        assert opened["status"] == "open" and opened["waiting_on"] is None
        assert (await tx.get(tickets, lock["id"]))["status"] == "on_hold"
    overview = await client.get(list_url, headers=ADMIN_OPS)
    assert [item["need_id"] for item in overview.json()["items"]] == [reports[0]["need_id"]]

    dismiss_url = f"{case_url}/assignment-classification/dismiss"
    dismissal = {
        "need_id": reports[0]["need_id"],
        "reason": "Staff found no work required. The door code is 8730142.",
    }
    await _post(client, dismiss_url, headers=ADMIN_GC, body=dismissal, status=403)
    await _post(client, dismiss_url, body={**dismissal, "need_id": target["id"]}, status=409)
    dismissed = await _post(client, dismiss_url, body=dismissal)
    assert dismissed["status"] == "dismissed"
    assert await _post(client, dismiss_url, body=dismissal) == dismissed
    overview = await client.get(list_url, headers=ADMIN_OPS)
    assert overview.json()["items"] == []
    async with services.db.tx() as tx:
        audit = await tx.one(
            tx.select(
                feedback,
                feedback.c.case_id == lock["case_id"],
                feedback.c.reason == "assignment_classification_dismissed",
            )
        )
        assert (
            "8730142" not in audit["note"] and f"{{{{cred:{SOURCE}:door_code}}}}" in audit["note"]
        )
        assert (
            audit["decision_id"] is None and audit["effects"][0]["need_id"] == dismissal["need_id"]
        )
        assert (await tx.get(cases, lock["case_id"]))["status"] == "open"
    assert (await _post(client, f"{LESSONS}/review"))["items"] == []
