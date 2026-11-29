"""Private operator chats and real assignment offers."""

import asyncio
import json
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from conftest import ADMIN_GC, ADMIN_OPS, ADMIN_PM, SERVICE, actor

from app.cases.service import ensure_case
from app.db.models import copilot_proposals, planning_work, promises, ticket_updates, tickets, units
from app.events.worker import drain
from app.llm.types import ModelOutput, ToolCall
from app.messages.store import add_inbound, conversation_for, guest_thread
from app.operating_lessons.routing import LOCK_REVIEW
from app.planning.service import lock_calendar
from app.ports.permission import PermissionAnswer
from app.replay.pack_loader import load_pack
from app.tickets.service import create
from scripts.prepare_peak_planning_pack import LOFT, WORK_CHECKOUT, prep
from tests.test_property_api import PM_LINDENHOF_STEP_UP

pytestmark = pytest.mark.anyio
CHATS = "/api/v1/operator-copilot/chats"
LOFT_CHECKOUT = "rsv-844fbcc19919"
QUESTION = "What did we promise this guest, and when does the next guest arrive?"
ASSIGN = "Assign these three tickets before the next guest arrives."
FROZEN_REPORT = json.loads((Path(__file__).parent / "fixtures" / "six-milestones.json").read_text())


async def _turn(client, chat_id, request_id, question, **kwargs):
    response = await client.post(
        f"{CHATS}/{chat_id}/turns",
        headers=ADMIN_OPS,
        json={"request_id": request_id, "text": question, **kwargs},
    )
    assert response.status_code == 200, response.text
    events = [json.loads(frame) for frame in response.text.splitlines()]
    assert events[-1]["type"] == "complete", events
    return events[-1]["chat"], events[:-1]


async def _open_jobs(app_client, tmp_path):
    client, services = app_client
    pack = tmp_path / "peak"
    prep(pack)
    await load_pack(services, pack)
    async with services.db.tx() as tx:
        case, _ = await ensure_case(tx, services, reservation_id=LOFT_CHECKOUT)
        job_ids = []
        for title, trade in (
            ("Tighten the cabinet handle", "handyman"),
            ("Secure the shelf bracket", "handyman"),
            ("Replace the unsupported fixture", "specialist_without_coverage"),
        ):
            row, _ = await create(
                tx,
                services,
                type="job",
                title=title,
                owner_type="team",
                owner_ref="central_ops",
                case_id=case["id"],
                unit_id=LOFT,
                trade=trade,
                skills=["on_site_check"],
                brief={"planning": {"duration_minutes": 30}},
            )
            job_ids.append(row["id"])
        unrelated, _ = await create(
            tx,
            services,
            type="job",
            title="Work in another flat",
            owner_type="team",
            owner_ref="central_ops",
            reservation_id=WORK_CHECKOUT,
        )
    response = await client.post(CHATS, headers=ADMIN_OPS, json={"case_id": case["id"]})
    assert response.status_code == 201, response.text
    chat = response.json()
    assert set(job_ids) <= {item["id"] for item in chat["available_tickets"]}
    return chat, job_ids, unrelated["id"]


async def test_private_chat_reads_current_promises_and_arrival(app_client, tmp_path):
    client, services = app_client
    chat, _, _ = await _open_jobs(app_client, tmp_path)
    async with services.db.tx() as tx:
        promise = await tx.insert(
            promises,
            {
                "case_id": chat["case_id"],
                "reservation_id": LOFT_CHECKOUT,
                "to_whom": "guest",
                "text": "Send the guest a repair update",
                "made_by": "staff",
                "due_at": services.now() + timedelta(hours=2),
            },
        )
    previous, events = await _turn(client, chat["id"], "commitment-first", QUESTION)
    assert [event["kind"] for event in events] == [
        "start",
        "get_guest_commitments",
        "get_next_arrival",
    ]
    answer = previous["messages"][-1]
    assert promise["text"] in answer["text"]
    booking_id = next(item["id"] for item in answer["sources"] if item["kind"] == "reservation")
    assert str(promise["id"]) in {item["id"] for item in answer["sources"]}
    assert booking_id in answer["text"]
    update = await client.post(
        "/api/v1/events",
        headers=SERVICE,
        json={
            "kind": "booking.updated",
            "dedupe_key": "copilot-booking-moved",
            "refs": {"reservation_id": booking_id, "check_in_time": "16:25"},
        },
    )
    assert update.status_code == 202, update.text
    await drain(services)
    refreshed, _ = await _turn(client, chat["id"], "commitment-second", QUESTION)
    assert "16:25" in refreshed["messages"][-1]["text"]
    assert refreshed["messages"][1]["text"] == answer["text"]
    assert (await client.get(f"{CHATS}/{chat['id']}", headers=ADMIN_OPS)).json() == refreshed
    assert (await client.get(CHATS, headers=ADMIN_GC)).json() == {"items": []}
    assert (await client.get(f"{CHATS}/{chat['id']}", headers=ADMIN_GC)).status_code == 404


async def test_model_can_only_call_current_scoped_tools(app_client, tmp_path, monkeypatch):
    client, services = app_client
    chat, _, unrelated = await _open_jobs(app_client, tmp_path)
    prompts = []

    async def scripted(tier, prompt, **options):
        prompts.append(prompt)
        assert options["capture_content"] is False
        assert options["use_cache"] is False
        names = {tool.name for tool in options["tools"] or []}
        assert names <= {"get_next_arrival", "get_guest_commitments"}
        if len(prompts) == 1:
            assert names == {"get_next_arrival", "get_guest_commitments"}
            return ModelOutput(
                None,
                [
                    ToolCall("get_guest_history", {"reservation_id": WORK_CHECKOUT}),
                    ToolCall("get_next_arrival", {"reservation_id": WORK_CHECKOUT}),
                    ToolCall("plan_selected_work", {"ticket_ids": [unrelated]}),
                ],
                "test",
                tier,
            )
        errors = [
            entry for entry in prompt.turns if entry.role == "tool" and "error" in entry.tool_result
        ]
        assert len(errors) == 3
        if len(prompts) == 2:
            return ModelOutput(None, [ToolCall(name, {}) for name in sorted(names)], "test", tier)
        assert not names
        assert any(
            entry.tool_name == "get_next_arrival" and entry.tool_result.get("next_arrival")
            for entry in prompt.turns
        )
        return ModelOutput("The guest arrives at an invented time.", [], "test", tier)

    monkeypatch.setattr(services.llm, "ask", scripted)
    result, _ = await _turn(client, chat["id"], "scope-check", QUESTION)
    answer = result["messages"][-1]
    assert "invented time" not in answer["text"]
    assert "booking" in answer["text"]
    assert all(source["id"] != WORK_CHECKOUT for source in answer["sources"])


async def test_draft_uses_latest_guest_message_and_never_sends(app_client, tmp_path):
    client, services = app_client
    chat, _, _ = await _open_jobs(app_client, tmp_path)
    async with services.db.tx() as tx:
        conversation = await conversation_for(tx, reservation_id=LOFT_CHECKOUT)
        incoming = await add_inbound(
            tx,
            services,
            conversation=conversation,
            at=services.now(),
            text="Do you have an update on the cabinet handle?",
            sender_type="guest",
            sender_name="Guest",
            source="test",
            case_id=chat["case_id"],
            idem_key="operator-draft-recent-guest-report",
        )
        promise = await tx.insert(
            promises,
            {
                "case_id": chat["case_id"],
                "reservation_id": LOFT_CHECKOUT,
                "to_whom": "guest",
                "text": "Send a repair progress update",
                "made_by": "staff",
            },
        )
        initial_thread = await guest_thread(tx, LOFT_CHECKOUT)
    result, _ = await _turn(
        client, chat["id"], "draft-reply", "Draft a calm private reply to the latest guest message."
    )
    message = result["messages"][-1]
    assert message["text"].startswith("Suggested reply")
    assert incoming["text"] in message["text"] and promise["text"] in message["text"]
    source_ids = {(item["kind"], item["id"]) for item in message["sources"]}
    assert ("guest_message", str(incoming["id"])) in source_ids
    assert ("promise", str(promise["id"])) in source_ids
    draft = message["text"].split("Latest guest message", 1)[0]
    assert "will" not in draft and "promise" not in draft
    async with services.db.tx() as tx:
        assert await guest_thread(tx, LOFT_CHECKOUT) == initial_thread


async def test_other_calendar_requests_are_outside_the_chat(app_client, tmp_path, monkeypatch):
    client, services = app_client
    chat, _, _ = await _open_jobs(app_client, tmp_path)

    async def invented(tier, prompt, **options):
        raise AssertionError("Unrelated calendar requests should not call the model")

    monkeypatch.setattr(services.llm, "ask", invented)
    result, _ = await _turn(
        client, chat["id"], "other-calendar", "What meetings are on the company calendar tomorrow?"
    )
    message = result["messages"][-1]
    assert "cannot look up meetings" in message["text"]
    assert not message["sources"]


async def test_lock_review_can_be_selected_but_never_dispatched(app_client, tmp_path):
    client, services = app_client
    chat, job_ids, _ = await _open_jobs(app_client, tmp_path)
    async with services.db.tx() as tx:
        handover, _ = await create(
            tx,
            services,
            type="handover",
            kind=LOCK_REVIEW,
            title="Review lock access",
            owner_type="team",
            owner_ref="central_ops",
            case_id=chat["case_id"],
            unit_id=LOFT,
            status="on_hold",
        )
    current = (await client.get(f"{CHATS}/{chat['id']}", headers=ADMIN_OPS)).json()
    assert handover["id"] in {item["id"] for item in current["available_tickets"]}
    result, _ = await _turn(
        client,
        chat["id"],
        "held-lock-assignment",
        ASSIGN,
        ticket_ids=[*job_ids[:2], handover["id"]],
        assignment_mode="apply",
    )
    proposals = result["proposals"][-1]["tickets"]
    held = next(item for item in proposals if item["id"] == handover["id"])
    assert held["ticket_status"] == "on_hold" and held["reason_code"] == "requires_team_review"
    assert not held["worker_id"] and not held["start"]
    assert sum(item["status"] == "offered" for item in proposals) == 2
    async with services.db.tx() as tx:
        assert (await tx.get(tickets, handover["id"]))["status"] == "on_hold"
        assert await tx.get(planning_work, handover["id"]) is None


async def test_apply_two_real_offers_and_leave_third_open(app_client, tmp_path):
    client, services = app_client
    chat, job_ids, unrelated = await _open_jobs(app_client, tmp_path)
    outside = await client.post(
        f"{CHATS}/{chat['id']}/turns",
        headers=ADMIN_OPS,
        json={"request_id": "outside", "text": ASSIGN, "ticket_ids": [unrelated]},
    )
    assert outside.status_code == 404
    result, events = await _turn(
        client,
        chat["id"],
        "authorized-assign",
        ASSIGN,
        ticket_ids=job_ids,
        assignment_mode="apply",
    )
    proposal = result["proposals"][-1]
    assert proposal["status"] == "applied", result
    assert "Saved 2 of 3" in result["messages"][-1]["text"]
    assert "apply_selected_work" in [event["kind"] for event in events]
    slots = [item for item in proposal["tickets"] if item["status"] == "offered"]
    assert len(slots) == 2 and all(item["worker_id"] for item in slots)
    starts = sorted(slots, key=lambda item: item["start"])
    assert datetime.fromisoformat(starts[0]["end"]) <= datetime.fromisoformat(starts[1]["start"])
    blocked = [item for item in proposal["tickets"] if item["status"] == "open"]
    assert [item["id"] for item in blocked] == [job_ids[2]]
    assert blocked[0]["reason_code"] == "qualified_coverage_missing"

    repeat, _ = await _turn(
        client,
        chat["id"],
        "authorized-assign",
        ASSIGN,
        ticket_ids=list(reversed(job_ids)),
        assignment_mode="apply",
    )
    assert repeat == result
    before = await client.get(f"/api/v1/operations/plan?unit_id={LOFT}", headers=ADMIN_OPS)
    assert {item["ticket_id"] for item in before.json()["items"] if item["planned_start"]} >= set(
        job_ids[:2]
    )
    async with services.db.tx() as tx:
        for slot in slots:
            row = await tx.get(tickets, slot["id"])
            assert row["status"] == "offered" and row["offer_count"] == 1
            assert row["worker_id"] == slot["worker_id"]
            assert (await tx.get(planning_work, row["id"]))["reserved_period"]
            audit = await tx.all(tx.select(ticket_updates, ticket_updates.c.ticket_id == row["id"]))
            assert any("assignment_offered" == item["body"].get("outcome") for item in audit)
        assert (await tx.get(tickets, job_ids[2]))["status"] == "open"
        assert await tx.get(planning_work, job_ids[2]) is None
    assert (
        await client.post(
            f"{CHATS}/{chat['id']}/proposals/{proposal['id']}/apply", headers=ADMIN_PM
        )
    ).status_code == 404

    slot = slots[0]
    declined = await client.post(
        f"/api/v1/vendor/tickets/{slot['id']}/decline",
        headers=actor(
            "vendor",
            f"worker:{slot['worker_id']}",
            vendor_id=slot["vendor_id"],
            worker_id=slot["worker_id"],
        ),
        json={"reason": "Unavailable", "offer_generation": 1},
    )
    assert declined.status_code == 200, declined.text
    await drain(services)
    async with services.db.tx() as tx:
        row = await tx.get(tickets, slot["id"])
        assert row["worker_id"] != slot["worker_id"]
        work = await tx.get(planning_work, slot["id"])
        assert slot["worker_id"] in work["declined_worker_ids"]


async def test_confirmation_refreshes_stale_plan_and_checks_permission(
    app_client, tmp_path, monkeypatch
):
    client, services = app_client
    chat, job_ids, _ = await _open_jobs(app_client, tmp_path)
    result, _ = await _turn(
        client,
        chat["id"],
        "review",
        "Show options to schedule these tickets.",
        ticket_ids=job_ids,
    )
    proposal = result["proposals"][-1]
    assert proposal["status"] == "pending"
    assert sum(item["status"] == "proposed" for item in proposal["tickets"]) == 2
    async with services.db.tx() as tx:
        assert (await tx.get(tickets, job_ids[0]))["status"] == "open"
        await tx.set(tickets, job_ids[0], title="Updated ticket title")

    confirmation_url = f"{CHATS}/{chat['id']}/proposals"
    stale = await client.post(f"{confirmation_url}/{proposal['id']}/apply", headers=ADMIN_OPS)
    assert stale.status_code == 409, stale.text
    current = stale.json()["error"]["details"]["chat"]
    assert [item["status"] for item in current["proposals"]] == ["stale", "pending"]
    refreshed = current["proposals"][-1]
    assert any(item["title"] == "Updated ticket title" for item in refreshed["tickets"])
    new_url = f"{confirmation_url}/{refreshed['id']}/apply"
    permission = services.permission.check

    async def needs_approval(actor, action, resource, context):
        if action == "tool:assign_vendor":
            assert resource["city"] == "Berlin"
            assert context["trade"] == "handyman"
            return PermissionAnswer(decision="ask", reason="Approve coverage first")
        return await permission(actor, action, resource, context)

    monkeypatch.setattr(services.permission, "check", needs_approval)
    denied = await client.post(new_url, headers=ADMIN_OPS)
    assert denied.status_code == 403 and denied.json()["error"]["code"] == "approval_required"
    async with services.db.tx() as tx:
        assert (await tx.get(tickets, job_ids[0]))["status"] == "open"
    monkeypatch.setattr(services.permission, "check", permission)
    first, replay = await asyncio.gather(
        client.post(new_url, headers=ADMIN_OPS), client.post(new_url, headers=ADMIN_OPS)
    )
    assert first.status_code == replay.status_code == 200, (first.text, replay.text)
    assert first.json() == replay.json()
    assert first.json()["proposals"][-1]["status"] == "applied"


async def test_plan_without_feasible_slots_cannot_be_confirmed(app_client, tmp_path, monkeypatch):
    client, services = app_client
    chat, job_ids, _ = await _open_jobs(app_client, tmp_path)
    result, _ = await _turn(client, chat["id"], "blocked-plan", ASSIGN, ticket_ids=[job_ids[2]])
    proposal = result["proposals"][-1]
    assert proposal["status"] == "blocked"
    assert proposal["tickets"][0]["reason_code"] == "qualified_coverage_missing"

    async def permission_check(*args):
        raise AssertionError("A blocked proposal requires no permission checks")

    monkeypatch.setattr(services.permission, "check", permission_check)
    url = f"{CHATS}/{chat['id']}/proposals/{proposal['id']}/apply"
    blocked = await client.post(url, headers=ADMIN_OPS)
    assert blocked.status_code == 409
    assert blocked.json()["error"]["code"] == "no_feasible_assignments"

    async with services.db.tx() as tx:
        saved = await tx.get(copilot_proposals, proposal["id"])
        assert saved["status"] == "blocked"
        await tx.set(copilot_proposals, proposal["id"], status="pending")
    legacy = await client.get(f"{CHATS}/{chat['id']}", headers=ADMIN_OPS)
    assert legacy.json()["proposals"][-1]["status"] == "blocked"
    rejected = await client.post(url, headers=ADMIN_OPS)
    assert rejected.status_code == 409
    assert rejected.json() == blocked.json()


@pytest.mark.parametrize("mode", ["manual", "direct"])
async def test_permission_wait_leaves_calendar_unlocked_and_rechecks_context(
    app_client, tmp_path, monkeypatch, mode
):
    client, services = app_client
    chat, job_ids, _ = await _open_jobs(app_client, tmp_path)
    if mode == "manual":
        result, _ = await _turn(
            client, chat["id"], "wait-for-confirmation", ASSIGN, ticket_ids=job_ids
        )
        proposal_id = result["proposals"][-1]["id"]

    started = asyncio.Event()
    release = asyncio.Event()
    original = services.permission.check

    async def delayed_permission(actor, action, resource, context):
        if action == "planning:replan":
            started.set()
            await release.wait()
        return await original(actor, action, resource, context)

    monkeypatch.setattr(services.permission, "check", delayed_permission)
    headers = ADMIN_OPS
    if mode == "manual":
        request = client.post(
            f"{CHATS}/{chat['id']}/proposals/{proposal_id}/apply", headers=headers
        )
    else:
        request = client.post(
            f"{CHATS}/{chat['id']}/turns",
            headers=headers,
            json={
                "request_id": "direct-permission-wait",
                "text": ASSIGN,
                "ticket_ids": job_ids,
                "assignment_mode": "apply",
            },
        )
    pending = asyncio.create_task(request)
    try:
        async with asyncio.timeout(8):
            await started.wait()
        async with asyncio.timeout(5), services.db.tx() as tx:
            await lock_calendar(tx)
            flat = await tx.get(units, LOFT)
            # Calendar coverage treats Berlin and BERLIN equally. Permission receives the literal city.
            await tx.set(units, LOFT, city=flat["city"].upper())
    finally:
        release.set()
        response = await pending

    if mode == "manual":
        assert response.status_code == 409, response.text
        out = response.json()["error"]["details"]["chat"]
    else:
        event = json.loads(response.text.splitlines()[-1])
        assert response.status_code == 200 and event["type"] == "complete", response.text
        out = event["chat"]
    assert [item["status"] for item in out["proposals"]] == ["stale", "pending"]
    assert out["proposals"][0]["tickets"] == out["proposals"][1]["tickets"]
    async with services.db.tx() as tx:
        assert (await tx.get(tickets, job_ids[0]))["status"] == "open"


async def test_approved_repair_and_dependent_clean_use_the_recorded_next_booking(app_client):
    client, services = app_client
    reservation_id = "rsv-03585cf0370c"
    next_booking_id = "rsv-972e641d2606"
    previous_note = "Use the existing linen supplies in the cupboard."
    async with services.db.tx() as tx:
        original_clean = await tx.one(
            tx.select(
                tickets,
                tickets.c.reservation_id == reservation_id,
                tickets.c.title.ilike("departure clean%"),
            )
        )
        await tx.set(
            tickets,
            original_clean["id"],
            brief={**original_clean["brief"], "notes": previous_note},
        )
    sent = await client.post(
        "/api/v1/guest/messages",
        headers=actor("guest", reservation_ids=[reservation_id]),
        json={"text": FROZEN_REPORT["initial_report"]},
    )
    assert sent.status_code == 202, sent.text
    await drain(services)
    async with services.db.tx() as tx:
        case_work = await tx.all(tx.select(tickets, tickets.c.reservation_id == reservation_id))
        repair = next(row for row in case_work if row["kind"] == "quote_request")
        clean = next(row for row in case_work if row["trade"] == "cleaning")
        lock = next(row for row in case_work if row["kind"] == LOCK_REVIEW)
        assert clean["id"] == original_clean["id"]
        assert clean["depends_on"] == [repair["id"]]
        assert clean["brief"]["notes"] == previous_note
        assert clean["brief"]["departure_cleanup"]["repair_ticket_ids"] == [repair["id"]]
    initial_cards = (await client.get("/api/v1/bootstrap")).json()["jobs"]
    clean_card = next(row for row in initial_cards if row["ticketId"] == clean["id"])
    assert previous_note in clean_card["notes"]
    assert "clean and dry the affected bathroom floor and tiles" in clean_card["notes"]
    assert f"#{repair['id']}" in clean_card["blocker"]
    vendor_id = int(repair["owner_ref"])
    vendor = actor("vendor", f"vendor:{vendor_id}", vendor_id=vendor_id)
    repair_url = f"/api/v1/vendor/tickets/{repair['id']}"
    accept = await client.post(f"{repair_url}/accept", headers=vendor, json={})
    assert accept.status_code == 200, accept.text
    quote = await client.post(
        f"{repair_url}/update",
        headers=vendor,
        json={
            "cost_estimate_eur": 650,
            "note": "Clear the blockage and test the toilet for leaks.",
        },
    )
    assert quote.status_code == 200, quote.text
    approval = await client.post(
        f"/api/v1/property/consents/{quote.json()['decision_ticket_id']}",
        headers=PM_LINDENHOF_STEP_UP,
        json={"answer": "yes"},
    )
    assert approval.status_code == 200, approval.text
    await drain(services)

    unit_id = repair["unit_id"]
    plan_url = f"/api/v1/operations/plan?unit_id={unit_id}"
    before = (await client.get(plan_url, headers=ADMIN_OPS)).json()["items"]
    before_rows = {row["ticket_id"]: row for row in before}
    assert before_rows[repair["id"]]["reason_code"] == "shift_unavailable"
    assert before_rows[clean["id"]]["reason_code"] == "waiting_on_dependency"
    opened = await client.post(CHATS, headers=ADMIN_OPS, json={"case_id": repair["case_id"]})
    assert opened.status_code == 201, opened.text
    result, _ = await _turn(
        client,
        opened.json()["id"],
        "confirmed-repair-clean-batch",
        FROZEN_REPORT["operator_assignment"],
        ticket_ids=[repair["id"], clean["id"], lock["id"]],
        assignment_mode="apply",
    )
    proposal = result["proposals"][-1]
    assert proposal["status"] == "applied", proposal
    outcomes = {row["id"]: row for row in proposal["tickets"]}
    repair_slot, clean_slot = outcomes[repair["id"]], outcomes[clean["id"]]
    assert repair_slot["status"] == clean_slot["status"] == "offered"
    assert repair_slot["vendor_id"] == vendor_id
    assert repair_slot["vendor_name"] == "Haustechnik Kowalczyk"
    assert clean_slot["worker_name"] and clean_slot["vendor_name"] == "CleanCrew Berlin"
    assert datetime.fromisoformat(repair_slot["start"]).date().isoformat() == "2026-11-30"
    assert datetime.fromisoformat(repair_slot["end"]) <= datetime.fromisoformat(clean_slot["start"])
    assert outcomes[lock["id"]]["reason_code"] == "requires_team_review"

    # A copy of the earlier database has the dependency and offer, but no derived notes.
    async with services.db.tx() as tx:
        latest_clean = await tx.get(tickets, clean["id"])
        old_brief = {
            key: value for key, value in latest_clean["brief"].items() if key != "departure_cleanup"
        }
        await tx.set(tickets, clean["id"], brief=old_brief)
    reschedule = await client.post(
        "/api/v1/operations/plan/replan", headers=ADMIN_OPS, json={"unit_ids": [unit_id]}
    )
    assert reschedule.status_code == 200, reschedule.text
    after = {row["ticket_id"]: row for row in reschedule.json()["items"]}
    for slot in (repair_slot, clean_slot):
        work = after[slot["id"]]
        assert work["arrival_reservation_id"] == next_booking_id
        assert datetime.fromisoformat(work["planned_start"]) == datetime.fromisoformat(
            slot["start"]
        )
    cleaner = actor(
        "vendor",
        f"worker:{clean_slot['worker_id']}",
        vendor_id=clean_slot["vendor_id"],
        worker_id=clean_slot["worker_id"],
    )
    details = await client.get(f"/api/v1/vendor/tickets/{clean['id']}", headers=cleaner)
    assert details.status_code == 200, details.text
    assert details.json()["notes"].count(previous_note) == 1
    assert details.json()["notes"].count("The guest reported a toilet overflow.") == 1
    assert f"#{repair['id']}" in details.json()["blocker"]
    async with services.db.tx() as tx:
        latest = await tx.get(tickets, repair["id"])
        assert latest["brief"]["quote"]["status"] == "approved"
        assert latest["owner_ref"] == str(vendor_id)
        assert latest["budget_ceiling_eur"] == latest["cost_estimate_eur"] == 650
        assert (await tx.get(tickets, lock["id"]))["status"] == "on_hold"
