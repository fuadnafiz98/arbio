"""Guest dashboard scope and behaviour (plan sections 24.3 and 28)."""

import json
from pathlib import Path

import pytest

from app.db.models import cases, events, feedback, messages, needs, tickets
from app.tickets import decisions
from tests.conftest import actor

pytestmark = pytest.mark.anyio
PACK = Path(__file__).resolve().parents[2] / "arbio-bbh-2026" / "data"

DANIEL = "rsv-198d6c3f0eda"  # Lindenhof Studio 11, arrives today (28 Nov)
ROBERT = "rsv-e4c67947410e"  # Kanalblick Work and Stay, arrives 3 Dec
STUDIO_11 = "unt-04d1cfc2733a"


def as_guest(rsv: str, verified: bool = False, **extra) -> dict[str, str]:
    return actor("guest", f"guest-{rsv}", reservation_ids=[rsv], verified=verified, **extra)


def studio_wifi() -> str:
    units = json.loads((PACK / "units.json").read_text())
    return next(u for u in units if u["resourceId"] == STUDIO_11)["profile"]["wifiDetails"][
        "password"
    ]


async def _case_with_need(services, rsv: str, unit: str) -> tuple[int, int]:
    async with services.db.tx() as tx:
        case = await tx.insert(
            cases,
            {"reservation_id": rsv, "sender_ref": rsv, "unit_id": unit, "title": "Door"},
        )
        need = await tx.insert(
            needs,
            {
                "case_id": case["id"],
                "summary": "The door does not open",
                "situation_type": "lockout",
            },
        )
    return case["id"], need["id"]


async def test_home_is_the_guests_own_stay_only(app_client):
    client, _ = app_client
    r = await client.get("/api/v1/guest", headers=as_guest(DANIEL))
    assert r.status_code == 200
    body = r.json()
    assert body["guest_first_name"] == "Daniel"
    assert body["unit_name"] == "Lindenhof Studio 11"
    assert (body["arrival"], body["departure"]) == ("2026-11-28", "2026-12-01")
    assert body["verified"] is False
    for path in ("/api/v1/guest", "/api/v1/guest/messages", "/api/v1/guest/access"):
        r = await client.get(path, params={"reservation_id": ROBERT}, headers=as_guest(DANIEL))
        assert r.status_code == 404, path
        assert r.json()["error"]["code"] == "not_found"
    r = await client.get("/api/v1/guest", headers=actor("vendor", "v", vendor_id=5))
    assert r.status_code == 403


async def test_access_needs_verification_and_the_stay_window(app_client):
    client, _ = app_client
    r = await client.get("/api/v1/guest/access", headers=as_guest(DANIEL))
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "not_verified"
    # Robert arrives on 3 December: verified, but before his check-in day.
    r = await client.get("/api/v1/guest/access", headers=as_guest(ROBERT, verified=True))
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "outside_stay_window"


async def test_access_returns_only_settled_codes(app_client):
    client, _ = app_client
    r = await client.get("/api/v1/guest/access", headers=as_guest(DANIEL, verified=True))
    assert r.status_code == 200
    codes = {c["kind"]: c for c in r.json()["codes"]}
    assert codes["wifi"] == {
        "kind": "wifi",
        "label": "Wifi password",
        "status": "confirmed",
        "value": studio_wifi(),
    }
    # The key box code is 1937 in a knowledge entry and 2580 in the unit note.
    assert codes["backup_key"]["status"] == "conflicting"
    assert codes["backup_key"]["value"] is None
    # Daniel's door code starts at 15:00; it is 10:00 now.
    assert codes["door_code"]["status"] == "not_yet_valid"
    assert codes["door_code"]["value"] is None
    assert "1937" not in r.text and "2580" not in r.text


async def test_verify_then_access(app_client):
    client, _ = app_client
    r = await client.post("/api/v1/guest/verify", headers=as_guest(DANIEL))
    assert r.status_code == 200
    assert r.json()["status"] == "passed"
    assert r.json()["masked_destination"]
    r = await client.get("/api/v1/guest", headers=as_guest(DANIEL))
    assert r.json()["verified"] is True
    r = await client.get("/api/v1/guest/access", headers=as_guest(DANIEL))
    assert r.status_code == 200


async def test_messages_oldest_first_without_scheduled_ones(app_client):
    client, services = app_client
    r = await client.get("/api/v1/guest/messages", headers=as_guest(ROBERT))
    assert r.status_code == 200
    items = r.json()["items"]
    assert items
    assert [m["at"] for m in items] == sorted(m["at"] for m in items)
    # The automatic check-in guide is scheduled for 1 December and is not shown yet.
    assert all("starts on 2026-12-03" not in m["text"] for m in items)


async def test_post_message_is_stored_and_queued(app_client):
    client, services = app_client
    r = await client.post(
        "/api/v1/guest/messages",
        json={"text": "The key box code 4471 does not work", "idem_key": "k1"},
        headers=as_guest(DANIEL),
    )
    assert r.status_code == 202
    body = r.json()
    async with services.db.tx() as tx:
        msg = await tx.get(messages, body["message_id"])
        ev = await tx.get(events, body["event_id"])
    assert msg["direction"] == "in" and msg["source"] == "dashboard"
    assert msg["sender_type"] == "guest"
    assert "4471" not in msg["text"]
    assert ev["kind"] == "guest_message"
    assert ev["refs"] == {"reservationResourceId": DANIEL, "message_id": msg["id"]}
    assert "4471" not in ev["text"]
    again = await client.post(
        "/api/v1/guest/messages",
        json={"text": "The key box code 4471 does not work", "idem_key": "k1"},
        headers=as_guest(DANIEL),
    )
    assert again.json()["message_id"] == body["message_id"]
    assert again.json()["duplicate"] is True


async def test_consent_is_answered_once_and_only_by_that_guest(app_client):
    client, services = app_client
    async with services.db.tx() as tx:
        t = await decisions.request(
            tx,
            services,
            kind="guest_consent",
            title="Move to Kanalblick Loft?",
            approver_type="guest",
            approver_ref=ROBERT,
            question="Are you happy to move to the Kanalblick Loft?",
            options=[{"id": "yes", "label": "Yes", "internal": "x"}, {"id": "no", "label": "No"}],
            reservation_id=ROBERT,
        )
    home = (await client.get("/api/v1/guest", headers=as_guest(ROBERT))).json()
    pending = home["pending_consents"]
    assert [p["id"] for p in pending] == [t["id"]]
    assert pending[0]["question"] == "Are you happy to move to the Kanalblick Loft?"
    assert pending[0]["options"] == [{"id": "yes", "label": "Yes"}, {"id": "no", "label": "No"}]
    r = await client.post(
        f"/api/v1/guest/consents/{t['id']}", json={"answer": "yes"}, headers=as_guest(DANIEL)
    )
    assert r.status_code == 404
    r = await client.post(
        f"/api/v1/guest/consents/{t['id']}", json={"answer": "yes"}, headers=as_guest(ROBERT)
    )
    assert r.status_code == 200
    assert r.json()["status"] == "decided"
    async with services.db.tx() as tx:
        row = await tx.get(tickets, t["id"])
    assert row["status"] == "decided" and row["result"]["answer"] == "yes"
    r = await client.post(
        f"/api/v1/guest/consents/{t['id']}", json={"answer": "no"}, headers=as_guest(ROBERT)
    )
    assert r.status_code == 409


async def test_items_and_resolved(app_client):
    client, services = app_client
    case_id, need_id = await _case_with_need(services, DANIEL, STUDIO_11)
    home = (await client.get("/api/v1/guest", headers=as_guest(DANIEL))).json()
    assert [i["id"] for i in home["items"]] == [need_id]
    item = home["items"][0]
    assert item["title"] == "The door does not open"
    assert item["status_text"].endswith(".")
    r = await client.post(
        "/api/v1/guest/resolved",
        json={"item_id": need_id, "solved": False, "note": "Still blinking red"},
        headers=as_guest(ROBERT),
    )
    assert r.status_code == 404
    r = await client.post(
        "/api/v1/guest/resolved",
        json={"item_id": need_id, "solved": False, "note": "Still blinking red"},
        headers=as_guest(DANIEL),
    )
    assert r.status_code == 202
    async with services.db.tx() as tx:
        ev = await tx.get(events, r.json()["event_id"])
        fb = await tx.get(feedback, r.json()["feedback_id"])
    assert ev["kind"] == "feedback"
    assert ev["refs"]["need_id"] == need_id and ev["refs"]["solved"] is False
    assert ev["refs"]["source"] == "guest" and ev["refs"]["case_id"] == case_id
    assert (fb["from_type"], fb["reason"], fb["case_id"]) == ("guest", "not_solved", case_id)
    r = await client.post(
        "/api/v1/guest/resolved",
        json={"item_id": need_id, "solved": True},
        headers=as_guest(DANIEL),
    )
    assert r.status_code == 202 and r.json()["feedback_id"] is None
