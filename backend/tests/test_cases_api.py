"""Cases, sessions, faults and decisions; takeover and live assist (plan sections 20, 24.7)."""

from datetime import datetime, timedelta

import pytest

from app.agent.session import append, ensure
from app.cases.service import ensure_case
from app.db.models import (
    assist_items,
    cases,
    decisions,
    events,
    feedback,
    messages,
    needs,
    promises,
    style_examples,
    tickets,
)
from app.events.worker import drain
from app.faults.service import add_impact, open_fault
from app.ingest.credentials import known_values
from app.messages.store import guest_thread
from app.tickets.service import create
from tests.conftest import ADMIN_GC, ADMIN_PM, actor

pytestmark = pytest.mark.anyio

SARAH = "rsv-03585cf0370c"


async def _sarah_case(services) -> int:
    async with services.db.tx() as tx:
        case, _ = await ensure_case(tx, services, reservation_id=SARAH)
    return int(case["id"])


@pytest.mark.parametrize("blocker", [None, "need", "promise"], ids=["finished", "need", "promise"])
async def test_only_owning_staff_complete_repair_handover(app_client, blocker):
    client, services = app_client
    case_id = await _sarah_case(services)
    now = services.now()
    async with services.db.tx() as tx:
        await tx.set(cases, case_id, last_guest_message_at=now, last_reply_at=now)
        repaired = await tx.insert(
            needs,
            {
                "case_id": case_id,
                "summary": "The guest confirmed the tap no longer leaks",
                "situation_type": "something_broken",
                "proof": {"all_of": ["vendor_done_proven", "guest_confirms"]},
                "proof_seen": ["vendor_done_proven", "guest_confirms"],
                "status": "met",
                "closed_at": now,
            },
        )
        job, _ = await create(
            tx,
            services,
            type="job",
            title="Repair the tap",
            owner_type="vendor",
            owner_ref="1",
            case_id=case_id,
            need_id=repaired["id"],
            proof_type="staff_note",
            status="proven",
        )
        await tx.set(
            tickets,
            job["id"],
            proof=[{"kind": "staff_note", "note": "Valve replaced", "by_role": "vendor"}],
        )
        task, _ = await create(
            tx,
            services,
            type="handover",
            title="Review the completed repair",
            owner_type="team",
            owner_ref="guest_comm_de_at",
            case_id=case_id,
            proof_type="staff_note",
        )
        if blocker == "need":
            outstanding = await tx.insert(
                needs,
                {
                    "case_id": case_id,
                    "summary": "Guest still needs an arrival time",
                    "situation_type": "guest_question",
                },
            )
        elif blocker == "promise":
            outstanding = await tx.insert(
                promises,
                {
                    "case_id": case_id,
                    "to_whom": "guest",
                    "text": "Send the written repair report",
                    "made_by": "staff",
                },
            )

    takeover = await client.post(f"/api/v1/cases/{case_id}/takeover", headers=ADMIN_GC, json={})
    assert takeover.status_code == 200 and takeover.json()["case"]["mode"] == "person"
    snapshot = (await client.get("/api/v1/bootstrap")).json()
    case = next(row for row in snapshot["cases"] if row["id"] == str(case_id))
    projected = next(row for row in case["tasks"] if row["id"] == str(task["id"]))
    assert projected["ticketType"] == "handover"
    assert projected["ownerType"] == "team" and projected["ownerRef"] == "guest_comm_de_at"
    assert projected["rawStatus"] == "open" and not projected["done"]

    url = f"/api/v1/tickets/{task['id']}"
    note = {"note": "Reviewed the repair and guest confirmation."}
    for action, body in (("done", note), ("proof", {"kind": "staff_note", **note})):
        response = await client.post(f"{url}/{action}", headers=ADMIN_PM, json=body)
        assert response.status_code == 403
        assert response.json()["error"]["code"] == "wrong_team"
    async with services.db.tx() as tx:
        stored = await tx.get(tickets, task["id"])
        assert stored["status"] == "open" and not stored["proof"]

    response = await client.post(f"{url}/done", headers=ADMIN_GC, json=note)
    assert response.status_code == 200 and response.json()["status"] == "proven"
    await drain(services)

    async with services.db.tx() as tx:
        stored = await tx.get(tickets, task["id"])
        assert stored["status"] == "proven" and stored["proof"][0]["note"] == note["note"]
        event = await tx.first(
            tx.select(
                events,
                events.c.kind == "ticket_update",
                events.c.refs["ticket_id"].as_integer() == task["id"],
                events.c.refs["what"].astext == "proven",
            )
        )
        assert event["status"] == "done", event["error"]
        case = await tx.get(cases, case_id)
        assert case["mode"] == "person"
        assert case["status"] == ("open" if blocker else "closed")
        if blocker:
            record = await tx.get(needs if blocker == "need" else promises, outstanding["id"])
            assert record["status"] == "open"
        else:
            assert case["closed_at"]


async def test_takeover_assist_suggestion_and_send_once(app_client):
    client, services = app_client
    case_id = await _sarah_case(services)

    r = await client.post(f"/api/v1/cases/{case_id}/takeover", json={}, headers=ADMIN_GC)
    assert r.status_code == 200, r.text
    assert r.json()["case"]["mode"] == "person"
    assert r.json()["case"]["behind_person"] == "Lena Hartmann"
    assert r.json()["assist_item_ids"]

    panel = (await client.get(f"/api/v1/cases/{case_id}/assist", headers=ADMIN_GC)).json()
    action = panel["next_action"]
    assert action["owner"] == "Lena Hartmann"
    assert action["due_at"] and "Sarah" in action["what"]
    suggestion = panel["suggested_reply"]
    assert suggestion is not None
    assert all(c["passed"] for c in suggestion["checks"]), suggestion["checks"]
    assert suggestion["text"].startswith("Hi Sarah")
    assert suggestion["translation_en"]
    # The forwarded building email is the cause: the person sees it and the reply cites it.
    assert any(i["kind"] == "email" for i in panel["linked_items"])
    assert "16:00" in suggestion["text"]
    assert any("16:00" in w["text"] for w in panel["warnings"])

    before = len(await _thread(services))
    r = await client.post(
        f"/api/v1/cases/{case_id}/messages",
        json={"text": suggestion["text"], "from_suggestion_id": suggestion["id"]},
        headers=ADMIN_GC,
    )
    assert r.status_code == 200, r.text
    message_id = r.json()["message_id"]
    thread = await _thread(services)
    assert len(thread) == before + 1
    sent = [m for m in thread if m["id"] == message_id]
    assert sent and sent[0]["text"] == suggestion["text"]
    assert sent[0]["sender_type"] == "staff" and sent[0]["sender_name"] == "Lena Hartmann"

    async with services.db.tx() as tx:
        case = await tx.get(cases, case_id)
        item = await tx.get(assist_items, suggestion["id"])
        ev = await tx.first(tx.select(events, events.c.dedupe_key == f"staffmsg:{message_id}"))
        edits = await tx.count(style_examples, style_examples.c.source == "staff_edit")
    assert case["staff_actions"] == 1
    assert item["used_at"] is not None
    assert ev is not None and ev["kind"] == "staff_message"
    assert ev["refs"] == {"case_id": case_id, "message_id": message_id}
    assert edits == 0  # sent unchanged

    # The conversation links the message to its draft, now sent and not edited.
    convo = (await client.get(f"/api/v1/cases/{case_id}/messages", headers=ADMIN_GC)).json()
    last = convo["items"][-1]
    assert last["id"] == message_id and last["direction"] == "out"
    assert last["reply_draft"] == {
        "id": suggestion["draft_id"],
        "status": "sent",
        "edited": False,
    }
    # The email is cited now, so the next assist turn neither repeats it nor lists it.
    await client.post(f"/api/v1/cases/{case_id}/takeover", json={}, headers=ADMIN_GC)
    panel = (await client.get(f"/api/v1/cases/{case_id}/assist", headers=ADMIN_GC)).json()
    assert not any(i["kind"] == "email" for i in panel["linked_items"])
    assert "planned work" not in panel["suggested_reply"]["text"]

    session = (await client.get(f"/api/v1/cases/{case_id}", headers=ADMIN_GC)).json()
    s = (await client.get(f"/api/v1/sessions/{session['session_id']}", headers=ADMIN_GC)).json()
    assert (s["subject_type"], s["subject_id"]) == ("case", case_id)
    assert s["last_seq"] >= 2  # two takeovers
    assert (await client.get("/api/v1/sessions/999999", headers=ADMIN_GC)).status_code == 404


async def test_staff_message_promise_is_extracted(app_client):
    client, services = app_client
    case_id = await _sarah_case(services)
    await client.post(f"/api/v1/cases/{case_id}/takeover", json={}, headers=ADMIN_GC)

    text = "Hi Sarah, I am calling the building management now. We will call you by 18:00."
    r = await client.post(
        f"/api/v1/cases/{case_id}/messages", json={"text": text}, headers=ADMIN_GC
    )
    assert r.status_code == 200, r.text
    assert len(r.json()["promise_ids"]) == 1
    async with services.db.tx() as tx:
        p = await tx.get(promises, r.json()["promise_ids"][0])
        case = await tx.get(cases, case_id)
    assert p["made_by"] == "80204b2637f39f058f9823c3"
    assert p["due_at"] == datetime.fromisoformat("2026-11-28T18:00:00+01:00")
    assert p["status"] == "open" and "18:00" in p["text"]
    assert case["next_update_due_at"] == p["due_at"]

    # The panel now shows the promise as the next thing owed.
    await client.post(f"/api/v1/cases/{case_id}/takeover", json={}, headers=ADMIN_GC)
    panel = (await client.get(f"/api/v1/cases/{case_id}/assist", headers=ADMIN_GC)).json()
    assert datetime.fromisoformat(panel["next_action"]["due_at"]) == p["due_at"]


async def test_staff_message_with_a_credential_is_always_refused(app_client):
    client, services = app_client
    case_id = await _sarah_case(services)
    async with services.db.tx() as tx:
        value = sorted(v for v in await known_values(tx, services.vault) if len(v) >= 6)[0]
    for ack in (False, True):
        r = await client.post(
            f"/api/v1/cases/{case_id}/messages",
            json={"text": f"Hi Sarah, the code is {value}.", "acknowledge_warnings": ack},
            headers=ADMIN_GC,
        )
        assert r.status_code == 409
        assert r.json()["error"]["code"] == "credential_in_text"
        assert value not in r.text
    async with services.db.tx() as tx:
        assert not await tx.count(messages, messages.c.text.contains(value))


async def test_failed_checks_can_be_acknowledged(app_client):
    client, services = app_client
    case_id = await _sarah_case(services)
    text = "Hi Sarah, the heating will work again at 13:00, it is shortly fixed."
    r = await client.post(
        f"/api/v1/cases/{case_id}/messages", json={"text": text}, headers=ADMIN_GC
    )
    assert r.status_code == 409
    err = r.json()["error"]
    assert err["code"] == "checks_failed"
    failed = {c["name"] for c in err["details"]["checks"] if not c["passed"]}
    assert "values_in_brief" in failed
    r = await client.post(
        f"/api/v1/cases/{case_id}/messages",
        json={"text": text, "acknowledge_warnings": True},
        headers=ADMIN_GC,
    )
    assert r.status_code == 200, r.text


async def test_takeover_held_by_colleague_and_force(app_client):
    client, services = app_client
    case_id = await _sarah_case(services)
    assert (
        await client.post(f"/api/v1/cases/{case_id}/takeover", headers=ADMIN_GC)
    ).status_code == 200
    r = await client.post(f"/api/v1/cases/{case_id}/takeover", json={}, headers=ADMIN_PM)
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "held_by_colleague"
    r = await client.post(
        f"/api/v1/cases/{case_id}/takeover",
        json={"force": True, "reason": "night"},
        headers=ADMIN_PM,
    )
    assert r.status_code == 200
    assert r.json()["case"]["behind_person"] == "Jonas Albrecht"
    # Taking it over again yourself is fine.
    r = await client.post(f"/api/v1/cases/{case_id}/takeover", json={}, headers=ADMIN_PM)
    assert r.status_code == 200


async def test_release_note_enters_session_and_becomes_event(app_client):
    client, services = app_client
    case_id = await _sarah_case(services)
    await client.post(f"/api/v1/cases/{case_id}/takeover", json={}, headers=ADMIN_GC)
    note = "Agreed with Sarah: update her by 15:00 about the heating."
    r = await client.post(f"/api/v1/cases/{case_id}/release", json={"note": note}, headers=ADMIN_GC)
    assert r.status_code == 200, r.text
    assert r.json()["case"]["mode"] == "agent"
    async with services.db.tx() as tx:
        ev = await tx.get(events, r.json()["event_id"])
        open_items = await tx.count(
            assist_items, assist_items.c.case_id == case_id, assist_items.c.dismissed_at.is_(None)
        )
    assert ev["kind"] == "staff_message" and ev["refs"] == {"case_id": case_id, "note": True}
    assert ev["text"] == note
    assert open_items == 0

    detail = (await client.get(f"/api/v1/cases/{case_id}", headers=ADMIN_GC)).json()
    sid = detail["session_id"]
    steps = (await client.get(f"/api/v1/sessions/{sid}/messages", headers=ADMIN_GC)).json()
    staff = [s for s in steps["items"] if s["role"] == "staff"]
    assert any(note in (s["text"] or "") for s in staff)
    assert all("raw" not in s for s in steps["items"])
    raw = (await client.get(f"/api/v1/sessions/{sid}/messages?raw=true", headers=ADMIN_GC)).json()
    assert all("raw" in s for s in raw["items"])

    again = await client.post(f"/api/v1/cases/{case_id}/release", json={}, headers=ADMIN_GC)
    assert again.status_code == 409


async def test_notes_stay_internal(app_client):
    client, services = app_client
    case_id = await _sarah_case(services)
    before = len(await _thread(services))
    r = await client.post(
        f"/api/v1/cases/{case_id}/notes",
        json={"text": "Called HV Brandl, voicemail."},
        headers=ADMIN_GC,
    )
    assert r.status_code == 200
    assert len(await _thread(services)) == before
    sid = r.json()["session_id"]
    steps = (await client.get(f"/api/v1/sessions/{sid}/messages", headers=ADMIN_GC)).json()
    assert steps["items"][-1]["role"] == "staff"
    assert steps["items"][-1]["text"] == "Called HV Brandl, voicemail."


async def test_case_detail_shape_and_list(app_client):
    client, services = app_client
    case_id = await _sarah_case(services)
    now = services.now()
    async with services.db.tx() as tx:
        fault, _ = await open_fault(
            tx,
            services,
            kind="planned_work",
            scope="building",
            scope_id="bld-c4dd6b9eba2c",
            symptom="No heating and no hot water, front building",
            owner_party="HV Brandl",
            eta_at=datetime.fromisoformat("2026-11-28T16:00:00+01:00"),
            eta_status="confirmed",
            source_ref="eml:9acba215-6b9d-4140-afae-b387688639c7",
        )
        await add_impact(tx, fault["id"], SARAH, case_id, state="confirmed")
        await tx.insert(
            promises,
            {
                "case_id": case_id,
                "reservation_id": SARAH,
                "to_whom": "guest",
                "text": "Update on the heating",
                "due_at": now + timedelta(hours=2),
                "made_by": "agent",
            },
        )
        session = await ensure(tx, "case", case_id)
        seq = await append(
            services,
            session["id"],
            "tool_call",
            tool="get_facts",
            raw={"args": {"subject": "unt-6afae923ccc8"}},
            tx=tx,
        )
        decision = await tx.insert(
            decisions,
            {
                "session_id": session["id"],
                "seq": seq,
                "case_id": case_id,
                "tool": "get_facts",
                "args": {"subject": "unt-6afae923ccc8"},
                "decided": "read the flat's facts",
                "level": "allow",
                "verdict": "done",
                "at": now,
            },
        )

    body = (await client.get(f"/api/v1/cases/{case_id}", headers=ADMIN_GC)).json()
    for key in (
        "case",
        "stay",
        "needs",
        "tickets",
        "pending",
        "promises",
        "faults",
        "facts",
        "session_id",
        "latest_decisions",
        "mode",
        "next_deadline_at",
        "owed",
        "what_next",
        "do_not_say",
    ):
        assert key in body, key
    assert body["stay"]["guest_name"] == "Sarah Whitfield"
    assert body["stay"]["unit_name"] == "Lindenhof Balcony 21"
    assert body["faults"][0]["state"] == "confirmed"
    assert body["promises"][0]["text"] == "Update on the heating"
    assert body["latest_decisions"][0]["id"] == decision["id"]
    owed_at = datetime.fromisoformat(body["owed"]["due_at"])
    assert owed_at == datetime.fromisoformat(body["next_deadline_at"])

    d = (await client.get(f"/api/v1/decisions/{decision['id']}", headers=ADMIN_GC)).json()
    assert d["decided"] == "read the flat's facts" and d["args"] == {"subject": "unt-6afae923ccc8"}
    steps = (
        await client.get(f"/api/v1/sessions/{body['session_id']}/messages", headers=ADMIN_GC)
    ).json()
    assert steps["items"][-1]["tool"] == "get_facts"
    assert steps["items"][-1]["args"] == {"subject": "unt-6afae923ccc8"}

    listed = (await client.get("/api/v1/cases?q=sarah", headers=ADMIN_GC)).json()
    assert [c["id"] for c in listed["items"]] == [case_id]
    assert listed["items"][0]["unit_name"] == "Lindenhof Balcony 21"
    assert (await client.get("/api/v1/cases?q=nobody", headers=ADMIN_GC)).json()["items"] == []

    faults_list = (await client.get("/api/v1/faults?status=open", headers=ADMIN_GC)).json()
    assert faults_list["items"][0]["id"] == fault["id"]
    one = (await client.get(f"/api/v1/faults/{fault['id']}", headers=ADMIN_GC)).json()
    assert one["impacts"][0]["guest_name"] == "Sarah Whitfield"
    assert one["impacts"][0]["state"] == "confirmed"
    assert one["session_id"]


async def test_case_facts_never_show_a_credential_value(app_client):
    client, services = app_client
    async with services.db.tx() as tx:
        case, _ = await ensure_case(tx, services, reservation_id="rsv-198d6c3f0eda")
        values = await known_values(tx, services.vault)
    body = await client.get(f"/api/v1/cases/{case['id']}", headers=ADMIN_GC)
    assert body.status_code == 200
    conflicting = [f for f in body.json()["facts"] if f["attribute"] == "backup_key_code"]
    assert conflicting and conflicting[0]["status"] == "conflicting"
    assert conflicting[0]["sources"] == 2 and conflicting[0]["value"].startswith("{{cred:")
    assert not any(v in body.text for v in values if len(v) >= 4)
    assert any("backup key code" in line for line in body.json()["do_not_say"])


async def test_assist_ask_and_dismiss(app_client):
    client, services = app_client
    case_id = await _sarah_case(services)
    await client.post(f"/api/v1/cases/{case_id}/takeover", json={}, headers=ADMIN_GC)

    r = await client.post(
        f"/api/v1/cases/{case_id}/assist/ask",
        json={"question": "Can they check out late tomorrow?"},
        headers=ADMIN_GC,
    )
    assert r.status_code == 200
    assert "check-out" in r.json()["answer"].lower()
    assert r.json()["sources"]

    r = await client.post(
        f"/api/v1/cases/{case_id}/assist/ask",
        json={"question": "Is there luggage storage in the building?"},
        headers=ADMIN_GC,
    )
    assert "luggage" in r.json()["answer"].lower()
    assert r.json()["sources"]

    panel = (await client.get(f"/api/v1/cases/{case_id}/assist", headers=ADMIN_GC)).json()
    email = next(i for i in panel["linked_items"] if i["kind"] == "email")
    r = await client.post(
        f"/api/v1/cases/{case_id}/assist/{email['id']}/dismiss",
        json={"reason": "already read it"},
        headers=ADMIN_GC,
    )
    assert r.status_code == 200
    async with services.db.tx() as tx:
        fb = await tx.first(tx.select(feedback, feedback.c.case_id == case_id))
    assert fb["reason"] == "assist_item_dismissed" and "already read it" in fb["note"]
    # A new assist turn does not bring back what the person dismissed.
    await client.post(f"/api/v1/cases/{case_id}/takeover", json={}, headers=ADMIN_GC)
    panel = (await client.get(f"/api/v1/cases/{case_id}/assist", headers=ADMIN_GC)).json()
    assert not any(i.get("key") == email["key"] for i in panel["linked_items"])

    missing = await client.post(
        f"/api/v1/cases/{case_id}/assist/999999/dismiss", json={}, headers=ADMIN_GC
    )
    assert missing.status_code == 404


async def test_admin_only(app_client):
    client, services = app_client
    case_id = await _sarah_case(services)
    guest = actor("guest", "g1", reservation_ids=[SARAH])
    assert (await client.get(f"/api/v1/cases/{case_id}", headers=guest)).status_code == 403
    assert (await client.get("/api/v1/cases/999999", headers=ADMIN_GC)).status_code == 404


async def _thread(services):
    async with services.db.tx() as tx:
        return await guest_thread(tx, SARAH)
