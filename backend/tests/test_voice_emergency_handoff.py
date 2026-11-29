import asyncio
from datetime import datetime

import pytest

from app.agent.handover import GUEST_SUPPORT_TEAM
from app.api.guest import GuestMessageIn
from app.api.ui.conversations import stay_for, submit
from app.db import models as db
from app.events.worker import drain
from app.main import app
from app.replies.templates import render_safety
from app.routing.danger import danger_kind

pytestmark = pytest.mark.anyio

RESERVATION = "rsv-3eeb36b503f1"
MAREK = "17f8847be6bf83c9f64c669a"
REPORT = "There is smoke coming from the kitchen and a smell of gas!"


async def report_danger(app_client):
    client, services = app_client
    services.clock.reset(datetime.fromisoformat("2026-11-28T03:00:00+01:00"))
    response = await client.post("/api/v1/voice/sessions", json={"reservationId": RESERVATION})
    assert response.status_code == 201, response.text
    sid = response.json()["sessionId"]
    calls = app.state.calls
    await calls.update(sid, allowed={"connecting"}, status="active_ai")
    stay = await stay_for(services, RESERVATION)
    services.wake.clear()
    submitted = asyncio.create_task(
        submit(services, stay, GuestMessageIn(text=REPORT), modality="audio_call_transcript")
    )
    try:
        await asyncio.wait_for(services.wake.wait(), timeout=3)
        await drain(services)
        reply = await asyncio.wait_for(submitted, timeout=3)
    finally:
        submitted.cancel()
    assert reply.emergency_reply == reply.ai_reply
    # The safety text is worded for the kind of danger (gas here), ISSUE.md issue 3.
    assert reply.emergency_reply.body == render_safety("en", kind=danger_kind(REPORT))
    assert reply.escalated_to_human

    async with services.db.tx() as tx:
        alert = await tx.get(db.messages, int(reply.emergency_reply.id))
        assert alert["event_id"] is not None
        assert alert["reply_draft_id"] is None
        case = await tx.get(db.cases, alert["case_id"])
        assert case["rank_band"] == 1
        assert case["mode"] == "person"
        assert "on_call_paged" not in case["flags"]
    return calls, sid


async def test_duty_staff_acknowledgment_requires_an_operator_connection(app_client):
    client, services = app_client
    calls, sid = await report_danger(app_client)
    ringing = await calls.handoff(sid, emergency=True)
    assert ringing.status == "handoff_ringing"
    assert ringing.operator_id == "Marek Nowak"
    assert ringing.handoff_shift_ends_at == "2026-11-28T07:00:00+01:00"
    assert ringing.handoff_ticket_id is not None
    assert ringing.handoff_acknowledged_at is None
    assert ringing.answered_at is None
    assert (
        services.bus.recent("call.incoming", limit=1)[0].body["payload"]["operatorId"]
        == "Marek Nowak"
    )

    accept_path = f"/api/v1/voice/sessions/{sid}/accept"
    wrong = await client.post(accept_path, json={"operatorId": "Lena Hartmann"})
    assert wrong.status_code == 403
    accepted = await client.post(accept_path, json={"operatorId": "Marek Nowak"})
    assert accepted.status_code == 200, accepted.text
    acknowledgment = accepted.json()
    assert acknowledgment["status"] == "handoff_ringing"
    assert acknowledgment["session"]["handoffStatus"] == "acknowledged"
    assert acknowledgment["session"]["handoffAcknowledgedAt"]
    assert acknowledgment["session"]["answeredAt"] is None
    access = acknowledgment["wsUrl"].split("&access=")[1]
    assert calls.valid_operator_token(sid, access)
    assert not calls.valid_operator_token(sid, None)

    connected = await calls.operator_joined(sid)
    assert connected.status == "active_human"
    assert connected.answered_at
    async with services.db.tx() as tx:
        case = await tx.get(db.cases, int(connected.case_id))
        assert case["behind_person"] == MAREK
        updates = await tx.all(
            tx.select(
                db.ticket_updates, db.ticket_updates.c.ticket_id == ringing.handoff_ticket_id
            ).order_by(db.ticket_updates.c.id)
        )
        assert [(row["body"]["state"], row["by"]) for row in updates] == [
            ("ringing", "system"),
            ("acknowledged", MAREK),
            ("connected", MAREK),
        ]


@pytest.mark.parametrize("rostered", [True, False])
async def test_unconnected_emergency_remains_in_the_team_queue(app_client, rostered):
    _, services = app_client
    calls, sid = await report_danger(app_client)
    if not rostered:
        services.clock.reset(datetime.fromisoformat("2026-12-02T03:00:00+01:00"))
    attempt = await calls.handoff(sid, emergency=True)
    if rostered:
        await calls.accept(sid, "Marek Nowak")
        await calls.expire_handoff(sid)
    current = await calls.get(sid)
    assert current.status == "active_ai"
    assert current.answered_at is None
    assert current.handoff_status == ("unanswered" if rostered else "unavailable")
    async with services.db.tx() as tx:
        case = await tx.get(db.cases, int(current.case_id))
        ticket = await tx.get(db.tickets, attempt.handoff_ticket_id)
        assert case["mode"] == "person"
        assert case["behind_person"] is None
        assert ticket["status"] == "open"
        assert ticket["owner_ref"] == GUEST_SUPPORT_TEAM
