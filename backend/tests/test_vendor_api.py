"""Vendor dashboard and vendor directory endpoints (plan section 24.4)."""

import json
import re
from datetime import datetime, timedelta

import pytest
import sqlalchemy as sa

from app.db.models import (
    credentials,
    events,
    reservations,
    ticket_updates,
    tickets,
    vendor_workers,
    vendors,
)
from app.identity.claims import Claims
from app.tickets.decisions import decide
from app.tickets.service import create
from tests.conftest import ADMIN_GC, ADMIN_OPS, ADMIN_PM, actor

pytestmark = pytest.mark.anyio

API = "/api/v1"
SAT_10 = datetime.fromisoformat("2026-11-28T10:00:00+01:00")
STUDIO_11 = "unt-04d1cfc2733a"  # Lindenhof Studio 11, Berlin; Daniel arrives 28 Nov 15:00
LOFT_31 = "unt-a80ad179fd0b"  # Lindenhof Loft 31, Berlin; guest in the flat until 1 Dec
KANALBLICK_LOFT = "unt-01c572fed84c"  # guest leaves 28 Nov 11:00


async def ids(services) -> dict[str, int]:
    async with services.db.tx() as tx:
        rows = await tx.all(tx.select(vendors))
        workers = await tx.all(tx.select(vendor_workers))
    out = {r["name"]: r["id"] for r in rows}
    out |= {w["name"]: w["id"] for w in workers}
    return out


def as_vendor(vendor_id: int, worker_id: int | None = None) -> dict[str, str]:
    claims = {"vendor_id": vendor_id}
    if worker_id is not None:
        claims["worker_id"] = worker_id
    return actor("vendor", f"vendor-user-{vendor_id}-{worker_id}", **claims)


async def new_job(services, vendor_id: int, **kw) -> int:
    async with services.db.tx() as tx:
        row, _ = await create(
            tx,
            services,
            type="job",
            title=kw.pop("title", "Change smart lock batteries"),
            owner_type="vendor",
            owner_ref=str(vendor_id),
            unit_id=kw.pop("unit_id", STUDIO_11),
            trade=kw.pop("trade", "handyman"),
            brief=kw.pop(
                "brief", {"body": "Change the batteries of the keypad.", "checklist": ["4x AA"]}
            ),
            **kw,
        )
        status = kw.get("status")
        if status and row["status"] != status:
            await tx.set(tickets, row["id"], status=status)
    return row["id"]


async def ticket(services, ticket_id: int):
    async with services.db.tx() as tx:
        return await tx.get(tickets, ticket_id)


# --------------------------------------------------------------------------- scope


async def test_vendor_sees_only_its_own_tickets(app_client):
    client, services = app_client
    v = await ids(services)
    clean = as_vendor(v["CleanCrew Berlin"])
    home = (await client.get(f"{API}/vendor", headers=clean)).json()
    assert home["vendor"]["name"] == "CleanCrew Berlin"
    today = {t["id"] for t in home["today"]}
    assert today  # Kanalblick Loft departure clean at 11:30
    listed = (await client.get(f"{API}/vendor/tickets?limit=200", headers=clean)).json()
    assert len(listed["items"]) == 53
    async with services.db.tx() as tx:
        kowalczyk_job = await tx.first(tx.select(tickets, tickets.c.pack_job_id == 31360996))
    r = await client.get(f"{API}/vendor/tickets/{kowalczyk_job['id']}", headers=clean)
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "not_found"
    r = await client.post(
        f"{API}/vendor/tickets/{kowalczyk_job['id']}/decline", headers=clean, json={"reason": "x"}
    )
    assert r.status_code == 404

    # A worker sees tickets assigned to them or to nobody.
    ana = as_vendor(v["CleanCrew Berlin"], v["Ana Popescu"])
    mine = (await client.get(f"{API}/vendor/tickets?limit=200", headers=ana)).json()["items"]
    assert mine and all(t["worker_id"] in (None, v["Ana Popescu"]) for t in mine)
    olena_job = next(t for t in listed["items"] if t["worker_id"] == v["Olena Shevchenko"])
    r = await client.get(f"{API}/vendor/tickets/{olena_job['id']}", headers=ana)
    assert r.status_code == 404


async def test_roles_are_enforced(app_client):
    client, services = app_client
    v = await ids(services)
    assert (await client.get(f"{API}/vendor", headers=ADMIN_PM)).status_code == 403
    assert (
        await client.get(f"{API}/vendors", headers=as_vendor(v["CleanCrew Berlin"]))
    ).status_code == 403
    assert (await client.get(f"{API}/vendor")).status_code == 401


async def test_no_brief_contains_a_guest_surname(app_client):
    client, services = app_client
    v = await ids(services)
    async with services.db.tx() as tx:
        surnames = {
            r["guest_last_name"]
            for r in await tx.all(tx.select(reservations))
            if r["guest_last_name"]
        }
        daniel = await tx.first(
            tx.select(reservations, reservations.c.unit_id == STUDIO_11).where(
                reservations.c.arrival_date == SAT_10.date()
            )
        )
    # A brief written carelessly still never shows the surname.
    planted = await new_job(
        services,
        v["Arbio Field Ops Berlin"],
        title=f"Batteries before {daniel['guest_name']} arrives",
        reservation_id=daniel["resource_id"],
        brief={
            "body": f"Mr {daniel['guest_last_name']} complained twice. Change the batteries.",
            "checklist": [f"Text {daniel['guest_last_name']} when done"],
        },
    )
    pattern = re.compile(r"(?<!\w)(" + "|".join(map(re.escape, surnames)) + r")(?!\w)")
    seen = 0
    for name in (
        "CleanCrew Berlin",
        "Sauber & Co Wien",
        "Arbio Field Ops Berlin",
        "Haustechnik Kowalczyk",
        "ElektroBlitz Berlin",
        "Installateur Wagner",
    ):
        headers = as_vendor(v[name])
        listed = await client.get(f"{API}/vendor/tickets?limit=200", headers=headers)
        assert not pattern.search(listed.text), name
        home = await client.get(f"{API}/vendor", headers=headers)
        assert not pattern.search(home.text), name
        for item in listed.json()["items"]:
            detail = await client.get(f"{API}/vendor/tickets/{item['id']}", headers=headers)
            assert detail.status_code == 200
            assert not pattern.search(detail.text), (name, item["id"], pattern.search(detail.text))
            seen += 1
    assert seen > 90
    planted_detail = (
        await client.get(
            f"{API}/vendor/tickets/{planted}", headers=as_vendor(v["Arbio Field Ops Berlin"])
        )
    ).json()
    assert "the guest" in planted_detail["body"]
    assert daniel["guest_last_name"] not in json.dumps(planted_detail, ensure_ascii=False)


# --------------------------------------------------------------------------- actions


async def test_accept_and_a_colleague_gets_409(app_client):
    client, services = app_client
    v = await ids(services)
    job = await new_job(services, v["CleanCrew Berlin"], trade="cleaning", unit_id=KANALBLICK_LOFT)
    olena = as_vendor(v["CleanCrew Berlin"], v["Olena Shevchenko"])
    ana = as_vendor(v["CleanCrew Berlin"], v["Ana Popescu"])
    planned = "2026-11-28T14:00:00+01:00"
    r = await client.post(
        f"{API}/vendor/tickets/{job}/accept", headers=olena, json={"planned_at": planned}
    )
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "accepted"
    row = await ticket(services, job)
    assert row["worker_id"] == v["Olena Shevchenko"]
    assert row["accepted_at"] == services.now()
    assert row["planned_at"] == datetime.fromisoformat(planned)
    r = await client.post(f"{API}/vendor/tickets/{job}/accept", headers=ana, json={})
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "already_accepted"
    async with services.db.tx() as tx:
        woke = await tx.all(tx.select(events, events.c.kind == "ticket_update"))
    assert any(e["refs"].get("ticket_id") == job and e["refs"]["what"] == "accepted" for e in woke)


async def test_repair_consent_and_completion_survive_turn_end_and_event_retry(
    app_client, monkeypatch, tmp_path
):
    from pydantic import SecretStr

    from app.agent.session import for_subject
    from app.agent.turn import run_turn
    from app.db.models import cases, needs
    from app.events.worker import drain
    from app.llm import gemini
    from app.llm.types import ModelOutput, ToolCall
    from app.routing.split import SplitResult

    client, services = app_client
    reservation = "rsv-42e3c5922f83"
    guest = actor("guest", "repair-guest", reservation_ids=[reservation])
    vendor_id = (await ids(services))["Installateur Wagner"]
    vendor = as_vendor(vendor_id)
    services.settings.llm_enabled = True
    services.settings.gemini_api_key = SecretStr("scripted-key")
    monkeypatch.setattr(services.settings, "upload_dir", tmp_path)
    asked_tools = []

    async def scripted(key, model, tier, prompt, tools, schema, **kwargs):
        if schema is SplitResult:
            data = SplitResult.model_validate(
                {
                    "language": "en",
                    "flags": [],
                    "needs": [
                        {
                            "summary": "Washing machine broken",
                            "situation_type": "something_broken",
                            "thing": "washing_machine",
                        }
                    ],
                }
            )
            return ModelOutput(data.model_dump_json(), [], model, tier, data=data)
        if schema is not None:
            raise ValueError("Use the deterministic reply drafter for this test")
        asked_tools.append({tool.name for tool in tools})
        if any(turn.role == "tool" for turn in prompt.turns):
            return ModelOutput(
                None,
                [
                    ToolCall("ask_guest_consent", {"kind": "entry", "question": "May we enter?"}),
                    ToolCall("finish_turn", {}),
                ],
                model,
                tier,
            )
        return ModelOutput(
            None,
            [
                ToolCall(
                    "open_tickets",
                    {
                        "tickets": [
                            {
                                "type": "job",
                                "title": "Washing machine repair",
                                "owner_type": "vendor",
                                "vendor_id": vendor_id,
                                "trade": "appliance",
                                "quote_required": True,
                                "proof_type": "photo",
                            }
                        ]
                    },
                )
            ],
            model,
            tier,
        )

    monkeypatch.setattr(gemini, "generate", scripted)
    sent = await client.post(
        f"{API}/guest/messages", headers=guest, json={"text": "The washing machine is broken."}
    )
    assert sent.status_code == 202
    await drain(services)
    assert len(asked_tools) == 2
    assert "ask_guest_consent" not in asked_tools[-1]
    services.settings.llm_enabled = False

    async with services.db.tx() as tx:
        case = await tx.first(tx.select(cases, cases.c.reservation_id == reservation))
        job = await tx.first(
            tx.select(tickets, tickets.c.case_id == case["id"], tickets.c.type == "job")
        )
        assert (
            await tx.count(
                tickets, tickets.c.case_id == case["id"], tickets.c.kind == "guest_consent"
            )
            == 0
        )
    job_id = job["id"]
    job_url = f"{API}/vendor/tickets/{job_id}"
    accepted = await client.post(f"{job_url}/accept", headers=vendor, json={})
    assert accepted.status_code == 200, accepted.text
    quote = await client.post(
        f"{job_url}/update",
        headers=vendor,
        json={"note": "Clean the filter and run a test cycle.", "cost_estimate_eur": 60},
    )
    assert quote.status_code == 200 and quote.json()["status"] == "accepted", quote.text
    requested = await client.post(f"{job_url}/request-entry", headers=vendor, json={})
    assert requested.status_code == 200, requested.text
    home = (await client.get(f"{API}/guest", headers=guest)).json()
    [consent] = home["pending_consents"]
    decision = await ticket(services, consent["id"])
    assert decision["decision"]["for_ticket_id"] == job_id
    assert requested.json()["consent_ticket_id"] == consent["id"]
    approved = await client.post(
        f"{API}/guest/consents/{consent['id']}", headers=guest, json={"answer": "yes"}
    )
    assert approved.status_code == 200, approved.text
    await drain(services)
    assert (await ticket(services, job_id))["status"] == "accepted"
    photo = await client.post(
        f"{API}/uploads",
        headers=vendor,
        files={"file": ("repair.jpg", b"\xff\xd8\xfftest", "image/jpeg")},
    )
    assert photo.status_code == 201, photo.text
    done = await client.post(
        f"{API}/vendor/tickets/{job_id}/done",
        headers=vendor,
        json={
            "note": "Ran a successful test cycle after cleaning the filter.",
            "photos": [photo.json()["url"]],
        },
    )
    assert done.status_code == 200, done.text
    assert done.json()["status"] == "proven"
    await drain(services)
    async with services.db.tx() as tx:
        case = await tx.first(tx.select(cases, cases.c.reservation_id == reservation))
        session = await for_subject(tx, "case", case["id"])
        completion = await tx.first(
            tx.select(
                events,
                events.c.kind == "ticket_update",
                events.c.refs["ticket_id"].as_integer() == job_id,
                events.c.refs["what"].as_string() == "proven",
            )
        )
    assert completion["status"] == "done"
    await run_turn(services, session["id"], [completion])

    thread = (await client.get(f"{API}/guest/messages", headers=guest)).json()
    updates = [
        m
        for m in thread["items"]
        if m["sender_type"] == "agent" and "reported completing the repair" in m["text"]
    ]
    assert len(updates) == 1
    async with services.db.tx() as tx:
        assert (
            await tx.count(tickets, tickets.c.case_id == case["id"], tickets.c.type == "job") == 1
        )
        assert (
            await tx.count(
                tickets, tickets.c.case_id == case["id"], tickets.c.kind == "guest_consent"
            )
            == 1
        )
        need = await tx.get(needs, (await tx.get(tickets, job_id))["need_id"])
    assert need["status"] == "open"
    assert "vendor_done_proven" in need["proof_seen"]

    services.settings.llm_enabled = True
    status_request = await client.post(
        f"{API}/guest/messages", headers=guest, json={"text": "Any news about the washing machine?"}
    )
    assert status_request.status_code == 202
    await drain(services)
    assert len(asked_tools) == 2
    services.settings.llm_enabled = False
    thread = (await client.get(f"{API}/guest/messages", headers=guest)).json()
    assert any(
        m["sender_type"] == "agent" and "confirm whether the repair" in m["text"]
        for m in thread["items"]
    )
    async with services.db.tx() as tx:
        assert (
            await tx.count(tickets, tickets.c.case_id == case["id"], tickets.c.type == "job") == 1
        )

    failed_repair = await client.post(
        f"{API}/guest/messages",
        headers=guest,
        json={"text": "Any news? The washing machine is still broken. The problem is not solved."},
    )
    assert failed_repair.status_code == 202
    await drain(services)
    async with services.db.tx() as tx:
        [retry] = await tx.all(
            tx.select(
                tickets,
                tickets.c.case_id == case["id"],
                tickets.c.type == "job",
                tickets.c.id != job_id,
            )
        )
        need = await tx.get(needs, need["id"])
    assert retry["trade"] == "appliance"
    assert retry["owner_ref"] == str(vendor_id)
    assert retry["status"] == "offered"
    assert retry["brief"]["quote_required"]
    assert retry["planned_at"] is None and retry["cost_estimate_eur"] is None
    assert need["status"] == "open"
    assert "guest_confirms" not in need["proof_seen"]
    assert "vendor_done_proven" not in need["proof_seen"]


async def test_decline_hands_back_to_property_management(app_client):
    client, services = app_client
    v = await ids(services)
    field_ops = v["Arbio Field Ops Berlin"]
    job = await new_job(services, field_ops)
    headers = as_vendor(field_ops)
    r = await client.post(
        f"{API}/vendor/tickets/{job}/decline", headers=headers, json={"reason": "car in repair"}
    )
    assert r.status_code == 200, r.text
    assert r.json()["handed_to"] == "property_management_de"
    row = await ticket(services, job)
    assert row["status"] == "open"
    assert (row["owner_type"], row["owner_ref"]) == ("team", "property_management_de")
    assert field_ops in row["excluded_vendor_ids"]
    async with services.db.tx() as tx:
        notes = await tx.all(tx.select(ticket_updates, ticket_updates.c.ticket_id == job))
        from app.vendors.match import find_vendors
        from app.vendors.stats import stats

        again = await find_vendors(
            tx,
            services,
            trade="handyman",
            skills=["lock_batteries"],
            unit_id=STUDIO_11,
            window_from=SAT_10,
            window_to=SAT_10 + timedelta(hours=10),
            exclude_vendor_ids=row["excluded_vendor_ids"],
        )
        st = await stats(tx, field_ops)
    assert any(n["kind"] == "note" and n["body"]["note"] == "car in repair" for n in notes)
    assert again["candidates"] == []
    assert st["declined"] == 1
    assert (await client.get(f"{API}/vendor/tickets/{job}", headers=headers)).status_code == 404


async def test_offer_becomes_a_choice_for_property_management(app_client):
    client, services = app_client
    v = await ids(services)
    k = v["Haustechnik Kowalczyk"]
    job = await new_job(services, k, title="Boiler shows F.28", trade="heating", unit_id=LOFT_31)
    r = await client.post(
        f"{API}/vendor/tickets/{job}/offer",
        headers=as_vendor(k),
        json={
            "slots": [
                {
                    "at": "2026-11-28T16:00:00+01:00",
                    "price_note": "weekend surcharge, 180 EUR call-out plus hours",
                    "callout_eur": 180,
                },
                {"at": "2026-11-30T08:00:00+01:00", "price_note": "normal rate"},
            ]
        },
    )
    assert r.status_code == 200, r.text
    dec = await ticket(services, r.json()["decision_ticket_id"])
    assert dec["type"] == "decision" and dec["kind"] == "choice"
    assert (dec["owner_type"], dec["owner_ref"]) == ("team", "property_management_de")
    options = dec["decision"]["options"]
    assert [o["id"] for o in options] == ["slot1", "slot2"]
    assert "180 EUR call-out" in options[0]["cost"]
    assert options[0]["amount_eur"] == 180
    assert dec["decision"]["for_ticket_id"] == job
    async with services.db.tx() as tx:
        upd = await tx.all(
            tx.select(
                ticket_updates, ticket_updates.c.ticket_id == job, ticket_updates.c.kind == "offer"
            )
        )
    assert upd[0]["body"]["decision_ticket_id"] == dec["id"]
    # Property Management picks the weekend slot; the vendor sees which one.
    pm = Claims(
        role="admin", sub="8f743b3dd2a2a18bd68c8663", team="property_management_de", step_up=True
    )
    async with services.db.tx() as tx:
        await decide(tx, services, dec["id"], pm, {"option_id": "slot1"})
    detail = (await client.get(f"{API}/vendor/tickets/{job}", headers=as_vendor(k))).json()
    assert any(
        "Your offer was answered" in c["what"] and "Sat 28 Nov 16:00" in c["what"]
        for c in detail["changes"]
    )


async def test_update_blocked_and_estimate_above_ceiling(app_client):
    client, services = app_client
    v = await ids(services)
    k = v["Haustechnik Kowalczyk"]
    headers = as_vendor(k)
    job = await new_job(
        services,
        k,
        title="Boiler shows F.28",
        trade="heating",
        unit_id=LOFT_31,
        budget_ceiling_eur=200,
    )
    assert (
        await client.post(f"{API}/vendor/tickets/{job}/accept", headers=headers, json={})
    ).status_code == 200
    r = await client.post(
        f"{API}/vendor/tickets/{job}/update",
        headers=headers,
        json={
            "note": "Ignition electrode broken",
            "blocked_on": "part",
            "eta": "2026-12-01T10:00:00+01:00",
        },
    )
    assert r.json()["status"] == "blocked"
    r = await client.post(
        f"{API}/vendor/tickets/{job}/update",
        headers=headers,
        json={"note": "New electrode and labour", "cost_estimate_eur": 420},
    )
    body = r.json()
    assert body["status"] == "on_hold"
    dec = await ticket(services, body["decision_ticket_id"])
    assert dec["kind"] == "owner_consent"
    assert dec["owner_ref"] == "7744564f62565b04b93a2314"
    assert dec["decision"]["options"] == []
    row = await ticket(services, job)
    assert float(row["cost_estimate_eur"]) == 420


@pytest.fixture
def upload_vendor_photo(app_client, monkeypatch, tmp_path):
    client, services = app_client
    monkeypatch.setattr(services.settings, "upload_dir", tmp_path)

    async def upload(headers):
        response = await client.post(
            f"{API}/uploads",
            headers=headers,
            files={"file": ("work.jpg", b"\xff\xd8\xffsample", "image/jpeg")},
        )
        assert response.status_code == 201
        return response.json()["url"]

    return upload


async def test_done_with_photos_is_proven(app_client, upload_vendor_photo):
    client, services = app_client
    v = await ids(services)
    clean = v["CleanCrew Berlin"]
    job = await new_job(
        services, clean, trade="cleaning", unit_id=KANALBLICK_LOFT, proof_type="photo"
    )
    headers = as_vendor(clean)
    await client.post(f"{API}/vendor/tickets/{job}/accept", headers=headers, json={})
    r = await client.post(
        f"{API}/vendor/tickets/{job}/done", headers=headers, json={"note": "Done"}
    )
    assert r.json()["status"] == "done_claimed"  # a note is not a photo

    job2 = await new_job(
        services,
        clean,
        trade="cleaning",
        unit_id=KANALBLICK_LOFT,
        proof_type="photo",
        title="Five towel sets",
    )
    await client.post(f"{API}/vendor/tickets/{job2}/accept", headers=headers, json={})
    r = await client.post(
        f"{API}/vendor/tickets/{job2}/done",
        headers=headers,
        json={"note": "Five sets", "photos": [await upload_vendor_photo(headers)]},
    )
    assert r.json()["status"] == "proven"
    row = await ticket(services, job2)
    assert any(p["kind"] == "photo" for p in row["proof"])


async def test_done_can_add_missing_photo_to_a_claimed_ticket(app_client, upload_vendor_photo):
    client, services = app_client
    vendor_ids = await ids(services)
    vendor_id = vendor_ids["CleanCrew Berlin"]
    headers = as_vendor(vendor_id)
    job = await new_job(services, vendor_id, proof_type="photo", status="accepted")
    job_url = f"{API}/vendor/tickets/{job}"
    done_url = f"{job_url}/done"
    progress_photo = await upload_vendor_photo(headers)
    response = await client.post(
        f"{job_url}/update",
        headers=headers,
        json={"note": "Work started", "photos": [progress_photo]},
    )
    assert response.status_code == 200
    assert not (await ticket(services, job))["proof"]

    response = await client.post(done_url, headers=headers, json={"note": "Work finished"})
    assert response.json()["status"] == "done_claimed"
    claimed = await ticket(services, job)
    services.clock.set(SAT_10 + timedelta(minutes=5))

    response = await client.post(done_url, headers=headers, json={"note": "Photo pending"})
    assert response.status_code == 409
    for bad_photo in (
        f"{API}/uploads/missing",
        "not-a-photo",
        await upload_vendor_photo(as_vendor(vendor_ids["Arbio Field Ops Berlin"])),
    ):
        rejected = await client.post(done_url, headers=headers, json={"photos": [bad_photo]})
        assert rejected.status_code == 422
        assert (await ticket(services, job))["status"] == "done_claimed"
    photos = [await upload_vendor_photo(headers)]
    response = await client.post(
        done_url, headers=as_vendor(vendor_ids["Arbio Field Ops Berlin"]), json={"photos": photos}
    )
    assert response.status_code == 404

    response = await client.post(done_url, headers=headers, json={"photos": photos})
    assert response.json() == {"id": job, "status": "proven", "reading": None}
    response = await client.post(done_url, headers=headers, json={"photos": photos})
    assert response.status_code == 409

    proven = await ticket(services, job)
    assert proven["proof"][:-1] == claimed["proof"]
    assert proven["proof"][-1]["kind"] == "photo"
    assert proven["proof"][-1]["urls"] == photos
    assert proven["result"] == {**claimed["result"], "photos": photos}

    response = await client.get(f"{API}/bootstrap")
    assert response.status_code == 200
    [reloaded_job] = [row for row in response.json()["jobs"] if row["ticketId"] == job]
    assert reloaded_job["rawStatus"] == "proven"
    logs = reloaded_job["proofLogs"]
    [progress_log] = [log for log in logs if log["text"] == "Work started"]
    [completion_note] = [log for log in logs if log["text"] == "Work finished"]
    [proof_log] = [log for log in logs if log["text"] == "Work photo submitted"]
    assert [attachment["url"] for attachment in progress_log["attachments"]] == [
        progress_photo.replace("/uploads/", "/ui/media/")
    ]
    assert completion_note["attachments"] == []
    assert [attachment["url"] for attachment in proof_log["attachments"]] == [
        photos[0].replace("/uploads/", "/ui/media/")
    ]

    async with services.db.tx() as tx:
        updates = await tx.all(
            tx.select(
                events,
                events.c.kind == "ticket_update",
                events.c.refs["ticket_id"].as_integer() == job,
            ).order_by(events.c.id)
        )
    assert [update["refs"]["what"] for update in updates] == ["photo", "done_claimed", "proven"]


async def test_done_with_a_reading_confirms_the_code_and_never_stores_it(app_client):
    client, services = app_client
    v = await ids(services)
    field_ops = v["Arbio Field Ops Berlin"]
    headers = as_vendor(field_ops)
    handle = "{{cred:unt-04d1cfc2733a:backup_key}}"  # conflicting in the pack: 1937 or 2580
    brief = {"body": "Read the backup key box code in the bike room.", "handle": handle}
    wrong = await new_job(
        services, field_ops, title="Check key box", proof_type="reading", brief=brief
    )
    right = await new_job(
        services, field_ops, title="Check key box again", proof_type="reading", brief=brief
    )
    for job in (wrong, right):
        await client.post(f"{API}/vendor/tickets/{job}/accept", headers=headers, json={})
    r = await client.post(
        f"{API}/vendor/tickets/{wrong}/done", headers=headers, json={"reading": {"code": "6061"}}
    )
    assert r.json() == {"id": wrong, "status": "done_claimed", "reading": {"match": False}}
    r = await client.post(
        f"{API}/vendor/tickets/{right}/done",
        headers=headers,
        json={"note": "Code 2580 opens it", "reading": {"code": "2580"}},
    )
    assert r.json()["status"] == "proven"
    assert r.json()["reading"] == {"match": True}
    row = await ticket(services, right)
    assert any(p["kind"] == "reading" and p["match"] is True for p in row["proof"])
    async with services.db.tx() as tx:
        creds = await tx.all(tx.select(credentials, credentials.c.handle == handle))
        texts = [
            json.dumps(dict(r), default=str)
            for r in await tx.all(tx.select(tickets, tickets.c.id.in_([wrong, right])))
        ]
        texts += [
            json.dumps(r["body"])
            for r in await tx.all(
                tx.select(ticket_updates, ticket_updates.c.ticket_id.in_([wrong, right]))
            )
        ]
        texts += [
            json.dumps(r["refs"]) + (r["text"] or "")
            for r in await tx.all(tx.select(events, events.c.kind == "ticket_update"))
        ]
    assert {c["status"] for c in creds} == {"confirmed", "superseded"}
    for text in texts:
        assert "2580" not in text and "6061" not in text


async def test_device_reading_stays_claimed(app_client, upload_vendor_photo):
    client, services = app_client
    v = await ids(services)
    field_ops = v["Arbio Field Ops Berlin"]
    headers = as_vendor(field_ops)
    job = await new_job(services, field_ops, proof_type="device_reading")
    await client.post(f"{API}/vendor/tickets/{job}/accept", headers=headers, json={})
    r = await client.post(
        f"{API}/vendor/tickets/{job}/done",
        headers=headers,
        json={
            "note": "New batteries",
            "photos": [await upload_vendor_photo(headers)],
            "reading": {"battery": 100},
        },
    )
    assert r.json()["status"] == "done_claimed"


# --------------------------------------------------------------------------- access


async def test_how_to_get_in_only_when_empty_and_inside_the_window(app_client):
    client, services = app_client
    v = await ids(services)
    clean = as_vendor(v["CleanCrew Berlin"])
    async with services.db.tx() as tx:
        job = await tx.first(
            tx.select(
                tickets,
                tickets.c.unit_id == KANALBLICK_LOFT,
                tickets.c.status == "accepted",
                tickets.c.planned_at == datetime.fromisoformat("2026-11-28T11:30:00+01:00"),
            )
        )
    # 10:00: the guest leaves at 11:00, so the flat is not empty.
    r = (await client.get(f"{API}/vendor/tickets/{job['id']}", headers=clean)).json()
    assert r["how_to_get_in"] is None
    assert "guest is staying" in r["how_to_get_in_reason"]
    services.clock.set(datetime.fromisoformat("2026-11-28T11:15:00+01:00"))
    r = (await client.get(f"{API}/vendor/tickets/{job['id']}", headers=clean)).json()
    assert r["how_to_get_in"] is not None, r["how_to_get_in_reason"]
    codes = {c["kind"]: c["value"] for c in r["how_to_get_in"]["codes"]}
    assert codes["building_code"] == "4471"
    assert "key_box" in codes
    assert r["how_to_get_in"]["flat_empty"] is True
    # Outside the planned window: nothing.
    services.clock.set(datetime.fromisoformat("2026-11-28T14:00:00+01:00"))
    r = (await client.get(f"{API}/vendor/tickets/{job['id']}", headers=clean)).json()
    assert r["how_to_get_in"] is None
    assert "from" in r["how_to_get_in_reason"]


async def test_how_to_get_in_needs_the_guest_consent_in_an_occupied_flat(app_client):
    client, services = app_client
    v = await ids(services)
    k = v["Haustechnik Kowalczyk"]
    headers = as_vendor(k)
    job = await new_job(
        services,
        k,
        title="Boiler shows F.28",
        trade="heating",
        unit_id=LOFT_31,
        planned_at=services.now() + timedelta(minutes=30),
    )
    await client.post(f"{API}/vendor/tickets/{job}/accept", headers=headers, json={})
    r = (await client.get(f"{API}/vendor/tickets/{job}", headers=headers)).json()
    assert r["how_to_get_in"] is None
    assert "not agreed" in r["how_to_get_in_reason"]
    async with services.db.tx() as tx:
        stay = await tx.first(
            tx.select(
                reservations,
                reservations.c.unit_id == LOFT_31,
                reservations.c.lifecycle_state == "during_stay",
            )
        )
        await create(
            tx,
            services,
            type="decision",
            kind="guest_consent",
            title="May the heating technician enter today?",
            owner_type="guest",
            owner_ref=stay["resource_id"],
            reservation_id=stay["resource_id"],
            unit_id=LOFT_31,
            decision={"kind": "guest_consent", "consent_kind": "entry", "options": []},
            status="decided",
        )
        await tx.execute(
            tx.update(tickets, tickets.c.kind == "guest_consent").values(
                result={"answer": "yes"}, decided_at=services.now()
            )
        )
    r = (await client.get(f"{API}/vendor/tickets/{job}", headers=headers)).json()
    assert r["how_to_get_in"] is not None, r["how_to_get_in_reason"]
    assert r["how_to_get_in"]["guest_consented"] is True
    assert any(c["kind"] == "door_code" for c in r["how_to_get_in"]["codes"])


# --------------------------------------------------------------------------- availability


async def test_profile_availability_and_time_off(app_client):
    client, services = app_client
    v = await ids(services)
    k = v["Haustechnik Kowalczyk"]
    headers = as_vendor(k)
    prof = (await client.get(f"{API}/vendor/profile", headers=headers)).json()
    assert prof["name"] == "Haustechnik Kowalczyk"
    assert {t["trade"] for t in prof["trades"]} == {"heating", "plumbing"}
    assert prof["areas"] == [{"city": "Berlin", "postcodes": None}]
    hours = [
        {"weekday": d, "from": "07:00", "to": "15:00", "mode": "regular"} for d in range(1, 6)
    ] + [
        {
            "weekday": 6,
            "from": "09:00",
            "to": "18:00",
            "mode": "emergency",
            "callout_eur": 180,
            "price_note": "plus hours",
        },
    ]
    r = await client.put(
        f"{API}/vendor/availability", headers=headers, json={"hours": hours, "max_parallel_jobs": 3}
    )
    assert r.status_code == 200, r.text
    assert r.json()["max_parallel_jobs"] == 3
    assert len(r.json()["hours"]) == 6
    # Listed prices change only through an admin.
    hours[-1]["callout_eur"] = 250
    r = await client.put(f"{API}/vendor/availability", headers=headers, json={"hours": hours})
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "price_change_needs_admin"

    offered = await new_job(
        services,
        k,
        title="Radiator cold",
        trade="heating",
        unit_id=LOFT_31,
        planned_at=datetime.fromisoformat("2026-12-02T09:00:00+01:00"),
    )
    later = await new_job(
        services,
        k,
        title="Check pressure",
        trade="heating",
        unit_id=LOFT_31,
        planned_at=datetime.fromisoformat("2026-12-10T09:00:00+01:00"),
    )
    r = await client.post(
        f"{API}/vendor/time-off",
        headers=headers,
        json={
            "from": "2026-12-01T00:00:00+01:00",
            "to": "2026-12-04T00:00:00+01:00",
            "reason": "holiday",
        },
    )
    assert r.status_code == 201, r.text
    off = r.json()
    assert off["handed_back"] == [offered]
    assert (await ticket(services, offered))["status"] == "open"
    assert (await ticket(services, offered))["owner_ref"] == "property_management_de"
    assert (await ticket(services, later))["status"] == "offered"
    prof = (await client.get(f"{API}/vendor/profile", headers=headers)).json()
    assert [t["id"] for t in prof["time_off"]] == [off["id"]]
    other = as_vendor(v["ElektroBlitz Berlin"])
    assert (
        await client.delete(f"{API}/vendor/time-off/{off['id']}", headers=other)
    ).status_code == 404
    assert (
        await client.delete(f"{API}/vendor/time-off/{off['id']}", headers=headers)
    ).status_code == 204
    assert (
        await client.delete(f"{API}/vendor/time-off/{off['id']}", headers=headers)
    ).status_code == 404


# --------------------------------------------------------------------------- directory


async def test_directory_list_and_record(app_client):
    client, services = app_client
    v = await ids(services)
    r = await client.get(f"{API}/vendors?trade=heating&city=Berlin", headers=ADMIN_PM)
    assert [i["name"] for i in r.json()["items"]] == ["Haustechnik Kowalczyk"]
    assert r.json()["next_cursor"] is None
    r = await client.get(f"{API}/vendors?internal=true", headers=ADMIN_PM)
    assert {i["name"] for i in r.json()["items"]} == {
        "Arbio Field Ops Berlin",
        "Arbio Field Ops Vienna",
    }
    r = await client.get(f"{API}/vendors?status=incomplete", headers=ADMIN_PM)
    assert [i["name"] for i in r.json()["items"]] == ["Malermeister Kunz"]
    page1 = (await client.get(f"{API}/vendors?limit=4", headers=ADMIN_PM)).json()
    page2 = (
        await client.get(f"{API}/vendors?limit=4&cursor={page1['next_cursor']}", headers=ADMIN_PM)
    ).json()
    assert len(page1["items"]) == 4 and page2["items"][0]["id"] != page1["items"][0]["id"]
    rec = (await client.get(f"{API}/vendors/{v['CleanCrew Berlin']}", headers=ADMIN_PM)).json()
    assert rec["stats"]["jobs_done"] == 33
    assert {w["name"] for w in rec["workers"]} == {"Olena Shevchenko", "Ana Popescu"}
    olena = next(w for w in rec["workers"] if w["name"] == "Olena Shevchenko")
    assert olena["weekdays"] == [1, 2, 4, 5, 6, 7]
    assert rec["recent_tickets"]
    assert (await client.get(f"{API}/vendors/99999", headers=ADMIN_PM)).status_code == 404


async def test_directory_create_patch_and_permissions(app_client):
    client, services = app_client
    body = {
        "name": "Schlüssel Express Berlin",
        "languages": ["de", "en"],
        "contacts": [{"type": "phone", "value": "+49 30 1234567"}],
        "base_city": "Berlin",
        "services": [{"trade": "locksmith", "skills": ["lockout"], "lead_time_days": 0}],
        "areas": [{"city": "Berlin"}],
        "hours": [
            {
                "weekdays": [1, 2, 3, 4, 5, 6, 7],
                "from": "00:00",
                "to": "23:59",
                "mode": "emergency",
                "callout_eur": 120,
            }
        ],
    }
    r = await client.post(f"{API}/vendors", headers=ADMIN_GC, json=body)
    assert r.status_code == 403
    r = await client.post(f"{API}/vendors", headers=ADMIN_PM, json=body)
    assert r.status_code == 201, r.text
    created = r.json()
    assert created["status"] == "active" and created["source"] == "admin"
    r = await client.get(
        f"{API}/vendors/match?trade=locksmith&unit_id={STUDIO_11}"
        "&from=2026-11-28T23:47:00%2B01:00&to=2026-11-29T02:00:00%2B01:00",
        headers=ADMIN_PM,
    )
    assert r.status_code == 200, r.text
    cand = r.json()["candidates"]
    assert [c["name"] for c in cand] == ["Schlüssel Express Berlin"]
    assert cand[0]["availability"]["mode"] == "emergency"
    r = await client.patch(
        f"{API}/vendors/{created['id']}", headers=ADMIN_OPS, json={"max_parallel_jobs": 4}
    )
    assert r.status_code == 200 and r.json()["max_parallel_jobs"] == 4
    r = await client.post(
        f"{API}/vendors", headers=ADMIN_PM, json={**body, "services": [{"trade": "astrology"}]}
    )
    assert r.status_code == 422 and r.json()["error"]["code"] == "unknown_trade"


async def test_directory_status_pause_and_approve(app_client):
    client, services = app_client
    v = await ids(services)
    field_ops = v["Arbio Field Ops Berlin"]
    job = await new_job(services, field_ops)
    r = await client.post(
        f"{API}/vendors/{field_ops}/status",
        headers=ADMIN_PM,
        json={"status": "paused", "reason": "x"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "paused"
    assert r.json()["handed_back"] == [job]
    assert (await ticket(services, job))["status"] == "open"
    # Approving an incomplete vendor needs Property Management and contact details.
    kunz = v["Malermeister Kunz"]
    r = await client.post(
        f"{API}/vendors/{kunz}/status", headers=ADMIN_OPS, json={"status": "active"}
    )
    assert r.status_code == 403
    r = await client.post(
        f"{API}/vendors/{kunz}/status", headers=ADMIN_PM, json={"status": "active"}
    )
    assert r.status_code == 409 and r.json()["error"]["code"] == "no_contact"
    await client.patch(
        f"{API}/vendors/{kunz}",
        headers=ADMIN_PM,
        json={"contacts": [{"type": "phone", "value": "+49 30 7654321"}]},
    )
    r = await client.post(
        f"{API}/vendors/{kunz}/status", headers=ADMIN_PM, json={"status": "active"}
    )
    assert r.status_code == 200 and r.json()["status"] == "active"


async def test_directory_coverage_preferences_and_trades(app_client):
    client, services = app_client
    v = await ids(services)
    r = await client.get(f"{API}/vendors/coverage", headers=ADMIN_PM)
    assert r.status_code == 200
    body = r.json()
    assert body["from"] == "2026-11-28T09:00:00Z"
    rows = {(i["trade"], i["city"]): i for i in body["items"]}
    assert rows[("locksmith", "Berlin")]["status"] == "none"
    assert rows[("heating", "Berlin")]["emergency_from"] == "2026-11-28T09:00:00Z"

    pref = {
        "scope_type": "property",
        "scope_id": "prp-0efd576848a5",
        "trade": "heating",
        "vendor_id": v["Haustechnik Kowalczyk"],
        "kind": "preferred",
        "reason": "knows the boilers in Lindenhof",
    }
    r = await client.put(f"{API}/vendor-preferences", headers=ADMIN_PM, json=pref)
    assert r.status_code == 200 and r.json()["kind"] == "preferred"
    r = await client.put(
        f"{API}/vendor-preferences", headers=ADMIN_PM, json={**pref, "kind": "avoid"}
    )
    assert r.json()["kind"] == "avoid"
    r = await client.get(
        f"{API}/vendors/match?trade=heating&skills=gas_boiler&unit_id={LOFT_31}", headers=ADMIN_PM
    )
    assert r.json()["candidates"][0]["preference"] == "avoid"
    assert (
        await client.get(f"{API}/vendors/match?trade=heating&unit_id=unt-nope", headers=ADMIN_PM)
    ).status_code == 404

    trades = (await client.get(f"{API}/trades", headers=ADMIN_PM)).json()["items"]
    assert {"slug": "locksmith", "title": "Locksmith"} in trades
    r = await client.post(
        f"{API}/trades",
        headers=ADMIN_PM,
        json={"slug": "window_cleaning", "title": "Window cleaning"},
    )
    assert r.status_code == 201
    r = await client.post(
        f"{API}/trades", headers=ADMIN_PM, json={"slug": "window_cleaning", "title": "Again"}
    )
    assert r.status_code == 409
    r = await client.post(f"{API}/trades", headers=ADMIN_GC, json={"slug": "roofing", "title": "R"})
    assert r.status_code == 403
    async with services.db.tx() as tx:
        n = await tx.scalar(sa.text("select count(*) from trades"))
    assert n == 10
