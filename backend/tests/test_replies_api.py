"""Reply drafts API (plan section 24.9)."""

from datetime import datetime

import pytest

from app.cases.service import ensure_case
from app.db.models import conversations, messages, reply_drafts, style_examples
from app.ingest.credentials import known_values
from app.messages.store import guest_thread
from app.replies.brief import Brief, Point
from app.replies.pipeline import run_pipeline
from tests.conftest import ADMIN_GC, ADMIN_PM

pytestmark = pytest.mark.anyio

SARAH = "rsv-03585cf0370c"


async def _needs_staff_draft(services) -> int:
    brief = Brief(
        reservation_id=SARAH,
        first_name="Sarah",
        sensitive=True,
        points=[
            Point(
                key="planned_work",
                params={
                    "what": "heating and hot water",
                    "until": "2026-11-28T16:00:00+01:00",
                    "source": "HV Brandl",
                },
            )
        ],
        next_update_at=datetime.fromisoformat("2026-11-28T11:00:00+01:00"),
    )
    async with services.db.tx() as tx:
        case, _ = await ensure_case(tx, services, reservation_id=SARAH)
        result = await run_pipeline(
            tx, services, case=case, brief=brief, mode="agent", idem_key="api:sensitive"
        )
    assert result["status"] == "needs_staff"
    return result["draft_id"]


async def test_list_and_read_drafts(app_client):
    client, services = app_client
    draft_id = await _needs_staff_draft(services)
    listed = (await client.get("/api/v1/replies?status=needs_staff", headers=ADMIN_GC)).json()
    assert [d["id"] for d in listed["items"]] == [draft_id]
    assert listed["next_cursor"] is None
    assert (await client.get("/api/v1/replies?status=sent", headers=ADMIN_GC)).json()["items"] == []
    one = (await client.get(f"/api/v1/replies/{draft_id}", headers=ADMIN_GC)).json()
    for key in (
        "id",
        "case_id",
        "audience",
        "language",
        "draft",
        "translation_en",
        "brief",
        "checks",
        "critic",
        "status",
    ):
        assert key in one, key
    assert one["status"] == "needs_staff" and one["audience"] == "guest"
    assert {"name", "passed", "detail"} <= set(one["checks"][0])
    assert {"score", "notes"} <= set(one["critic"])
    assert (await client.get("/api/v1/replies/999999", headers=ADMIN_GC)).status_code == 404


async def test_send_edited_draft_runs_the_checks_again(app_client):
    client, services = app_client
    draft_id = await _needs_staff_draft(services)
    edited = (
        "Hi Sarah, we are so sorry. The building management works on the heating until about "
        "16:00, and we will update you at 13:00."
    )
    r = await client.post(
        f"/api/v1/replies/{draft_id}/send", json={"final_text": edited}, headers=ADMIN_GC
    )
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "checks_failed"
    failed = [c for c in r.json()["error"]["details"]["checks"] if not c["passed"]]
    assert [c["name"] for c in failed] == ["values_in_brief"]
    assert "13:00" in failed[0]["detail"]

    r = await client.post(
        f"/api/v1/replies/{draft_id}/send",
        json={"final_text": edited, "acknowledge_warnings": True},
        headers=ADMIN_GC,
    )
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "sent"
    message_id = r.json()["message_id"]
    async with services.db.tx() as tx:
        draft = await tx.get(reply_drafts, draft_id)
        thread = await guest_thread(tx, SARAH)
        examples = await tx.all(tx.select(style_examples, style_examples.c.source == "staff_edit"))
    assert draft["status"] == "sent" and draft["edited"] and draft["final"] == edited
    assert draft["sent_by"] == "80204b2637f39f058f9823c3"
    assert [m["text"] for m in thread if m["id"] == message_id] == [edited]
    assert [e["text"] for e in examples] == [edited]
    logged = [r for r in services.analytics.history["reply_log"] if r["draft_id"] == draft_id]
    assert logged[-1]["staff_edited"] == 1 and logged[-1]["sent_by"] == "staff"

    again = await client.post(f"/api/v1/replies/{draft_id}/send", json={}, headers=ADMIN_GC)
    assert again.status_code == 200 and again.json()["message_id"] == message_id


async def test_send_unchanged_draft(app_client):
    client, services = app_client
    draft_id = await _needs_staff_draft(services)
    r = await client.post(f"/api/v1/replies/{draft_id}/send", json={}, headers=ADMIN_GC)
    assert r.status_code == 200, r.text
    async with services.db.tx() as tx:
        draft = await tx.get(reply_drafts, draft_id)
        n = await tx.count(style_examples, style_examples.c.source == "staff_edit")
    assert draft["status"] == "sent" and not draft["edited"]
    assert n == 0


async def test_credential_in_edited_text_can_never_be_acknowledged(app_client):
    client, services = app_client
    draft_id = await _needs_staff_draft(services)
    async with services.db.tx() as tx:
        value = sorted(v for v in await known_values(tx, services.vault) if len(v) >= 6)[-1]
    for ack in (False, True):
        r = await client.post(
            f"/api/v1/replies/{draft_id}/send",
            json={"final_text": f"Hi Sarah, your code is {value}.", "acknowledge_warnings": ack},
            headers=ADMIN_GC,
        )
        assert r.status_code == 409
        assert r.json()["error"]["code"] == "credential_in_text"
    async with services.db.tx() as tx:
        assert not await tx.count(messages, messages.c.text.contains(value))
        assert (await tx.get(reply_drafts, draft_id))["status"] == "needs_staff"


async def test_property_manager_draft_needs_property_management(app_client):
    client, services = app_client
    brief = Brief(
        audience="property_manager",
        points=[Point(key="custom", params={"text": "The heating in the front building is off."})],
    )
    async with services.db.tx() as tx:
        row = await tx.insert(
            reply_drafts,
            {
                "audience": "property_manager",
                "recipient_ref": "prp-0efd576848a5",
                "language": "en",
                "brief": brief.model_dump(mode="json"),
                "draft": "Hello, the heating in the front building is off until about 16:00.",
                "translation_en": "Hello, the heating in the front building is off.",
                "checks": [],
                "status": "needs_staff",
                "at": services.now(),
            },
        )
    denied = await client.post(
        f"/api/v1/replies/{row['id']}/send",
        json={"final_text": "Hello, the heating in the front building is off."},
        headers=ADMIN_GC,
    )
    assert denied.status_code == 403
    assert denied.json()["error"]["code"] == "not_permitted"
    ok = await client.post(
        f"/api/v1/replies/{row['id']}/send",
        json={"final_text": "Hello, the heating in the front building is off."},
        headers=ADMIN_PM,
    )
    assert ok.status_code == 200, ok.text
    async with services.db.tx() as tx:
        msg = await tx.get(messages, ok.json()["message_id"])
        conv = await tx.get(conversations, msg["conversation_id"])
    assert (conv["counterpart_type"], conv["counterpart_ref"]) == (
        "property_manager",
        "prp-0efd576848a5",
    )
