"""The harness, gate and routing mechanisms most likely to go wrong (plan section 28)."""

from datetime import UTC, datetime, timedelta

import pytest
import sqlalchemy as sa

from app.agent import session as sessions
from app.agent.compensation import propose
from app.cases.service import ensure_case
from app.db.models import (
    agent_sessions,
    cases,
    events,
    messages,
    needs,
    pending_calls,
    playbook_versions,
    reservations,
    session_messages,
    tickets,
)
from app.events.envelope import EventIn
from app.events.queue import enqueue
from app.events.worker import drain
from app.gate import gate
from app.playbooks import store
from app.tickets import decisions as decision_tickets
from app.tickets.service import create, notify_sessions
from app.tools.registry import ToolCtx, registry
from tests.conftest import ADMIN_GC, ADMIN_OPS, ADMIN_PM, actor

pytestmark = pytest.mark.anyio
SARAH = "rsv-03585cf0370c"
DANIEL = "rsv-198d6c3f0eda"
ANNA = "rsv-3eeb36b503f1"


async def guest_says(client, services, rid, text, verified=False):
    headers = actor("guest", f"guest:{rid}", reservation_ids=[rid], verified=verified)
    r = await client.post("/api/v1/guest/messages", json={"text": text}, headers=headers)
    assert r.status_code == 202, r.text
    await drain(services)


async def outgoing(services, case_id):
    async with services.db.tx() as tx:
        return await tx.all(
            tx.select(
                messages, messages.c.case_id == case_id, messages.c.direction == "out"
            ).order_by(messages.c.id)
        )


async def case_of(services, rid):
    async with services.db.tx() as tx:
        return await tx.first(tx.select(cases, cases.c.reservation_id == rid))


async def ctx_for(services, rid, event_id=1):
    async with services.db.tx() as tx:
        case, _ = await ensure_case(tx, services, reservation_id=rid)
        s = await sessions.ensure(tx, "case", case["id"])
        ev = await tx.first(tx.select(events).order_by(events.c.id.desc()))
    return ToolCtx(services=services, session=s, case=case, event=ev)


async def test_a_repeated_call_creates_one_ticket(app_client):
    _, services = app_client
    async with services.db.tx() as tx:
        await enqueue(tx, services, EventIn(kind="timer", refs={}, text="x", dedupe_key="t1"))
    ctx = await ctx_for(services, SARAH)
    tool = registry.get("open_tickets")
    args = registry.validate(
        "open_tickets",
        {
            "tickets": [
                {
                    "type": "handover",
                    "title": "Check the radiators",
                    "owner_type": "team",
                    "owner_ref": "property_management_de",
                }
            ]
        },
    )
    first = await gate.submit(ctx, tool, args)
    second = await gate.submit(ctx, tool, args)  # a turn re-run after a crash
    assert first.status == second.status == "done"
    async with services.db.tx() as tx:
        assert await tx.count(tickets, tickets.c.title == "Check the radiators") == 1


async def test_a_lease_blocks_a_second_worker_until_it_expires(app_client):
    _, services = app_client
    ctx = await ctx_for(services, SARAH)
    async with services.db.tx() as tx:
        await tx.set(
            agent_sessions,
            ctx.session_id,
            lease_owner="other-worker",
            lease_until=datetime.now(UTC) + timedelta(minutes=1),
        )
    with pytest.raises(sessions.SessionBusy):
        async with sessions.lease(services, ctx.session_id):
            pass
    async with services.db.tx() as tx:
        await tx.set(
            agent_sessions, ctx.session_id, lease_until=datetime.now(UTC) - timedelta(seconds=1)
        )
    async with sessions.lease(services, ctx.session_id):  # a killed turn's lease is taken over
        pass


async def test_a_running_need_keeps_its_playbook_version(app_client):
    client, services = app_client
    await guest_says(
        client, services, SARAH, "The shower is ice cold and the radiators are cold too."
    )
    case = await case_of(services, SARAH)
    async with services.db.tx() as tx:
        need = await tx.first(tx.select(needs, needs.c.case_id == case["id"]))
        v1 = need["playbook_version_id"]
        row, body = await store.version(tx, v1)
        new = body.model_dump()
        new["guidance"] += " Also offer an electric heater."
        v2 = await store.add_version(
            tx, body.id, new, based_on=v1, change_reason="test", created_by="staff"
        )
        await store.set_status(tx, v2["id"], "active", by="test")
        need = await tx.get(needs, need["id"])
    assert need["playbook_version_id"] == v1


async def test_a_playbook_naming_an_unknown_tool_is_rejected(app_client):
    client, services = app_client
    body = {
        "id": "wasps",
        "title": "Wasps",
        "scope": "unit",
        "owner_team": "property_management_de",
        "body": {
            "steps": [{"goal": "x", "tools": ["launch_rocket"], "why": "y"}],
            "proof": {"any_of": ["guest_confirms"]},
        },
    }
    r = await client.post("/api/v1/playbooks", json=body, headers=ADMIN_PM)
    assert r.status_code == 422
    assert "launch_rocket" in str(r.json()["error"]["details"])


async def test_a_ticket_update_reaches_every_linked_case(app_client):
    _, services = app_client
    async with services.db.tx() as tx:
        a, _ = await ensure_case(tx, services, reservation_id=SARAH)
        b, _ = await ensure_case(tx, services, reservation_id="rsv-198d6c3f0eda")
        t, _ = await create(
            tx,
            services,
            type="job",
            title="Shared job",
            owner_type="team",
            owner_ref="property_management_de",
            case_id=a["id"],
            case_ids=[a["id"], b["id"]],
        )
        await notify_sessions(tx, services, t, "estimate", by="vendor")
        ev = await tx.first(
            tx.select(events, events.c.kind == "ticket_update").order_by(events.c.id.desc())
        )
    from app.routing.pipeline import route

    routed = await route(services, [ev])
    async with services.db.tx() as tx:
        subjects = {
            (await tx.get(agent_sessions, t.session_id))["subject_id"] for t in routed.targets
        }
    assert subjects == {a["id"], b["id"]}


async def test_a_decision_by_someone_without_authority_does_not_resume(app_client):
    client, services = app_client
    ctx = await ctx_for(services, "rsv-4008fed7aa7f")
    async with services.db.tx() as tx:
        ticket = await decision_tickets.request(
            tx,
            services,
            kind="amount",
            title="Compensation",
            approver_type="team",
            approver_ref="guest_comm_de_at",
            amount_eur=121,
            case_ids=[ctx.case_id],
            reservation_id="rsv-4008fed7aa7f",
            waiting=[
                {
                    "session_id": ctx.session_id,
                    "tool": "request_money_decision",
                    "args": {"amount_eur": 121, "basis": "x"},
                }
            ],
        )
    r = await client.post(
        f"/api/v1/tickets/{ticket['id']}/decide", json={"amount_eur": 50}, headers=ADMIN_OPS
    )
    assert r.status_code == 403
    async with services.db.tx() as tx:
        pending = await tx.first(tx.select(pending_calls, pending_calls.c.ref_id == ticket["id"]))
    assert pending["resolved_at"] is None
    r = await client.post(
        f"/api/v1/tickets/{ticket['id']}/decide",
        json={"amount_eur": 50},
        headers=actor("admin", "x", team="guest_comm_de_at"),
    )
    assert r.status_code == 403 and r.json()["error"]["code"] == "step_up_required"


def test_a_review_threat_does_not_change_the_amount():
    stay = {"total_price": 585.3, "nights": 4, "nightly_rate": 121}
    plain = propose(stay, family="heating", text="We had a night without heating. I want 40% back.")
    threat = propose(
        stay,
        family="heating",
        text="We had a night without heating. I want 40% back or I write a bad review.",
    )
    assert plain.amount_eur == threat.amount_eur == 121
    assert "review" not in threat.basis


async def test_wifi_question_solved_without_a_person(app_client):
    client, services = app_client
    guest = actor("guest", f"guest:{SARAH}", reservation_ids=[SARAH])
    r = await client.post("/api/v1/guest/verify", headers=guest)
    assert r.status_code == 200, r.text
    await drain(services)
    await guest_says(client, services, SARAH, "Hi, what is the wifi password?")
    case = await case_of(services, SARAH)
    sent = await outgoing(services, case["id"])
    assert any("{{cred:unt-6afae923ccc8:wifi}}" in m["text"] for m in sent)
    await guest_says(client, services, SARAH, "It works, thanks!")
    async with services.db.tx() as tx:
        rows = await tx.all(tx.select(needs, needs.c.case_id == case["id"]))
        n_tickets = await tx.count(
            tickets, (tickets.c.case_id == case["id"]) | tickets.c.case_ids.any(case["id"])
        )
        case = await tx.get(cases, case["id"])
    assert rows and all(n["status"] == "met" for n in rows)
    assert n_tickets == 0 and case["staff_actions"] == 0


async def test_an_unknown_problem_gets_a_reply_and_ends_with_a_draft_playbook(app_client):
    client, services = app_client
    await guest_says(client, services, SARAH, "There is a big wasps nest on the balcony railing.")
    case = await case_of(services, SARAH)
    sent = await outgoing(services, case["id"])
    assert sent and sent[0]["at"] <= case["created_at"] + timedelta(minutes=10)
    await guest_says(client, services, SARAH, "Your colleague removed it, it is solved, thank you!")
    async with services.db.tx() as tx:
        drafts = await tx.all(
            tx.select(playbook_versions, playbook_versions.c.playbook_id.like("learned_%"))
        )
        refused = await tx.scalar(
            sa.text("select count(*) from decisions where verdict = 'refused' and level = 'deny'")
        )
    assert drafts and drafts[0]["status"] == "draft"
    assert refused == 0


async def test_overdue_when_the_model_is_switched_off(app_client):
    client, services = app_client
    services.settings.offline_policy = False
    try:
        await guest_says(client, services, SARAH, "Hello, is the late check-out at 13:00 possible?")
        case = await case_of(services, SARAH)
        assert await outgoing(services, case["id"]) == []
        services.clock.set(services.now() + timedelta(minutes=30))
        from app.scheduler.loop import tick

        await tick(services)
        await drain(services)
        board = (await client.get("/api/v1/admin", headers=ADMIN_GC)).json()
        assert any(c["case_id"] == case["id"] and c["overdue"] for c in board["stuck_cases"])
    finally:
        services.settings.offline_policy = True


async def test_danger_goes_to_a_person_with_the_emergency_number(app_client):
    client, services = app_client
    await guest_says(
        client, services, SARAH, "There is smoke coming from the kitchen and a smell of gas!"
    )
    case = await case_of(services, SARAH)
    sent = await outgoing(services, case["id"])
    assert sent and "112" in sent[0]["text"]
    assert "windows" in sent[0]["text"]
    assert case["mode"] == "person" and case["priority"] == "critical"


async def test_weekend_call_out_becomes_a_decision_and_entry_waits_for_consent(app_client):
    client, services = app_client
    await guest_says(
        client, services, ANNA, "The boiler shows F.28 again. No heating, no hot water, 15 degrees."
    )
    async with services.db.tx() as tx:
        d = await tx.first(
            tx.select(
                tickets,
                tickets.c.type == "decision",
                tickets.c.owner_ref == "property_management_de",
                tickets.c.status == "open",
            )
        )
    assert d is not None
    ids = {o["id"] for o in d["decision"]["options"]}
    assert {"now", "regular"} <= ids
    assert "180" in str(d["decision"]["options"])


async def test_a_case_session_holds_only_its_own_guest(app_client):
    _, services = app_client
    from app.replay.sim import startup_sweep

    await startup_sweep(services)
    async with services.db.tx() as tx:
        guests = {r["resource_id"]: r["guest_name"] for r in await tx.all(tx.select(reservations))}
        for c in await tx.all(tx.select(cases, cases.c.reservation_id.isnot(None))):
            s = await sessions.for_subject(tx, "case", c["id"])
            if not s:
                continue
            text = " ".join(
                f"{r['text'] or ''} {r['raw']}"
                for r in await tx.all(
                    tx.select(session_messages, session_messages.c.session_id == s["id"])
                )
            )
            others = [
                n for rid, n in guests.items() if rid != c["reservation_id"] and n and n in text
            ]
            assert others == [], (c["reservation_id"], others[:3])


async def test_a_declined_offer_goes_to_the_next_vendor_never_back(app_client):
    client, services = app_client
    from app.db.models import vendors

    body = {
        "name": "Blitzblank Berlin",
        "internal": False,
        "languages": ["de", "en"],
        "contacts": [{"type": "phone", "value": "+49 30 0000 000"}],
        "base_city": "Berlin",
        "services": [{"trade": "cleaning", "skills": ["departure_clean"], "lead_time_days": 0}],
        "areas": [{"city": "Berlin", "postcodes": None}],
        "hours": [
            {"weekday": d, "from": "08:00", "to": "20:00", "mode": "regular"} for d in range(1, 8)
        ],
    }
    r = await client.post("/api/v1/vendors", json=body, headers=ADMIN_PM)
    assert r.status_code == 201, r.text
    new_id = r.json()["id"]
    async with services.db.tx() as tx:
        crew = await tx.first(tx.select(vendors, vendors.c.name == "CleanCrew Berlin"))
        case, _ = await ensure_case(
            tx, services, reservation_id=DANIEL
        )  # arrives tonight: the flat is empty
        await sessions.ensure(tx, "case", case["id"])
        t, _ = await create(
            tx,
            services,
            type="job",
            title="Extra clean",
            owner_type="vendor",
            owner_ref=str(crew["id"]),
            case_id=case["id"],
            unit_id="unt-04d1cfc2733a",
            trade="cleaning",
        )
    vendor = actor("vendor", "crew", vendor_id=crew["id"])
    r = await client.post(
        f"/api/v1/vendor/tickets/{t['id']}/decline", json={"reason": "no one free"}, headers=vendor
    )
    assert r.status_code == 200, r.text
    await drain(services)
    async with services.db.tx() as tx:
        t = await tx.get(tickets, t["id"])
    assert t["status"] == "offered" and t["owner_ref"] == str(new_id)
    assert crew["id"] in t["excluded_vendor_ids"]


async def test_a_re_offer_into_an_occupied_flat_waits_for_the_guests_yes(app_client):
    client, services = app_client
    from app.db.models import vendors

    async with services.db.tx() as tx:
        crew = await tx.first(tx.select(vendors, vendors.c.name == "CleanCrew Berlin"))
        case, _ = await ensure_case(tx, services, reservation_id=SARAH)
        await sessions.ensure(tx, "case", case["id"])
        t, _ = await create(
            tx,
            services,
            type="job",
            title="Extra clean",
            owner_type="vendor",
            owner_ref=str(crew["id"]),
            case_id=case["id"],
            unit_id="unt-6afae923ccc8",
            trade="cleaning",
        )
    new_vendor = {
        "name": "Blitzblank Berlin",
        "internal": False,
        "languages": ["de"],
        "contacts": [{"type": "phone", "value": "+49 30 0000 000"}],
        "base_city": "Berlin",
        "services": [{"trade": "cleaning", "skills": [], "lead_time_days": 0}],
        "areas": [{"city": "Berlin", "postcodes": None}],
        "hours": [
            {"weekday": d, "from": "08:00", "to": "20:00", "mode": "regular"} for d in range(1, 8)
        ],
    }
    r = await client.post("/api/v1/vendors", json=new_vendor, headers=ADMIN_PM)
    assert r.status_code == 201, r.text
    vendor = actor("vendor", "crew", vendor_id=crew["id"])
    r = await client.post(
        f"/api/v1/vendor/tickets/{t['id']}/decline", json={"reason": "busy"}, headers=vendor
    )
    assert r.status_code == 200
    await drain(services)
    async with services.db.tx() as tx:
        t = await tx.get(tickets, t["id"])
        consent = await tx.first(
            tx.select(tickets, tickets.c.kind == "guest_consent", tickets.c.reservation_id == SARAH)
        )
    assert t["status"] == "open"  # nobody is sent in yet
    assert consent is not None and consent["status"] == "open"


async def _unanswered_finding(services, rid, last_message_id):
    from app.routing.pipeline import route

    async with services.db.tx() as tx:
        await enqueue(
            tx,
            services,
            EventIn(
                kind="finding",
                refs={
                    "check": "unanswered",
                    "reservation_id": rid,
                    "last_message_id": last_message_id,
                    "deadline_at": services.now().isoformat(),
                    "situation_type": None,
                },
                text="unanswered",
                dedupe_key=f"unanswered-test:{last_message_id}",
            ),
        )
        ev = await tx.first(tx.select(events).order_by(events.c.id.desc()))
    return await route(services, [ev])


async def _thread_line(services, rid, minutes_ago, text, *, guest=True):
    from app.messages.store import add_inbound, conversation_for, send_outbound

    at = services.now() - timedelta(minutes=minutes_ago)
    async with services.db.tx() as tx:
        conv = await conversation_for(tx, reservation_id=rid)
        if guest:
            return await add_inbound(
                tx,
                services,
                conversation=conv,
                at=at,
                text=text,
                sender_type="guest",
                sender_name="Guest",
                source="api",
            )
        return await send_outbound(
            tx,
            services,
            conversation=conv,
            text=text,
            sender_type="agent",
            sender_name="Arbio",
            source="engine",
            at=at,
            idem_key=f"t:{rid}:{minutes_ago}",
        )


async def test_an_unanswered_finding_works_on_the_needs_of_its_own_message(app_client):
    _, services = app_client
    first = await _thread_line(services, ANNA, 30, "Could we get a baby cot for our son?")
    await _thread_line(services, ANNA, 25, "And please send the invoice.")
    await _thread_line(services, ANNA, 20, "Here is your invoice.", guest=False)

    routed = await _unanswered_finding(services, ANNA, first["id"])
    (target,) = routed.targets
    async with services.db.tx() as tx:
        rows = await tx.all(tx.select(needs, needs.c.id.in_(target.need_ids)))
    assert target.need_ids and len(rows) == len(target.need_ids)
    assert any("baby cot" in n["summary"].lower() for n in rows)
    assert not any("invoice" in n["summary"].lower() for n in rows)


async def test_an_unanswered_finding_answered_since_routes_nowhere(app_client):
    _, services = app_client
    first = await _thread_line(services, ANNA, 30, "Could we get a baby cot for our son?")
    await _thread_line(services, ANNA, 20, "Yes, we will check the cot.", guest=False)

    routed = await _unanswered_finding(services, ANNA, first["id"])
    assert routed.targets == []
