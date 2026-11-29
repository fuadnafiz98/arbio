"""Scheduled tasks, findings and the device report over the API (plan 24.11, 24.12), and
the one-off override that returns to the base schedule (plan section 28)."""

from datetime import datetime

import pytest

from app.scheduler import loop
from app.scheduler.handlers import startup_sweep
from app.scheduler.seed import SEED
from tests.conftest import ADMIN_PM, actor
from tests.test_scheduler_sweep import use_coverage

pytestmark = pytest.mark.anyio
BASE = "/api/v1"


async def _task(client, name: str) -> dict:
    r = await client.get(f"{BASE}/tasks", params={"created_by": "seed"}, headers=ADMIN_PM)
    assert r.status_code == 200, r.text
    return next(t for t in r.json()["items"] if t["name"] == name)


async def test_one_off_override_returns_to_base_schedule(app_client, monkeypatch):
    client, services = app_client
    use_coverage(monkeypatch)
    task = await _task(client, "lock_health")
    assert task["protected"] and task["schedule_value"] == "0 12 * * *"
    assert task["next_run_at"] == "2026-11-28T11:00:00Z"  # 12:00 Berlin

    r = await client.post(
        f"{BASE}/tasks/{task['id']}/next-run",
        json={"at": "2026-11-28T11:15:00+01:00", "reason": "confirm the battery change"},
        headers=ADMIN_PM,
    )
    assert r.status_code == 200, r.text
    moved = r.json()
    assert moved["effective_next_run_at"] == "2026-11-28T10:15:00Z"
    assert moved["next_run_at"] == "2026-11-28T11:00:00Z"  # the base is untouched
    assert moved["override_reason"].startswith("confirm the battery change")

    services.clock.set(datetime.fromisoformat("2026-11-28T11:14:00+01:00"))
    assert "lock_health" not in [r["task"] for r in await loop.tick(services)]

    services.clock.set(datetime.fromisoformat("2026-11-28T11:15:00+01:00"))
    ran = [r["task"] for r in await loop.tick(services)]
    assert ran.count("lock_health") == 1
    assert "lock_health" not in [r["task"] for r in await loop.tick(services)]

    after = (await client.get(f"{BASE}/tasks/{task['id']}/runs", headers=ADMIN_PM)).json()
    assert [(x["planned_at"], x["ran_at"]) for x in after["items"]] == [
        ("2026-11-28T10:15:00Z", "2026-11-28T10:15:00Z")
    ]
    task = await _task(client, "lock_health")
    assert task["override_next_run_at"] is None
    assert task["effective_next_run_at"] == "2026-11-28T11:00:00Z"  # 12:00 again
    assert task["last_run"]["outcome"] in ("found", "nothing")

    services.clock.set(datetime.fromisoformat("2026-11-28T12:00:00+01:00"))
    assert [r["task"] for r in await loop.tick(services)].count("lock_health") == 1
    task = await _task(client, "lock_health")
    assert task["effective_next_run_at"] == "2026-11-29T11:00:00Z"
    assert task["run_count"] == 2


async def test_override_can_be_cleared(app_client):
    client, _ = app_client
    task = await _task(client, "booking_overlap")
    url = f"{BASE}/tasks/{task['id']}/next-run"
    r = await client.post(
        url, json={"at": "2026-11-28T10:30:00+01:00", "reason": "x"}, headers=ADMIN_PM
    )
    assert r.json()["override_next_run_at"] == "2026-11-28T09:30:00Z"
    r = await client.delete(url, headers=ADMIN_PM)
    assert r.status_code == 200
    assert r.json()["override_next_run_at"] is None
    assert r.json()["effective_next_run_at"] == task["next_run_at"]


async def test_create_patch_and_validate_tasks(app_client):
    client, services = app_client
    body = {
        "name": "check Daniel's door",
        "handler": "wake_session",
        "params": {"case_id": None, "note": "is the door open?"},
        "schedule_kind": "interval",
        "schedule_value": "15m",
        "max_runs": 3,
    }
    r = await client.post(f"{BASE}/tasks", json=body, headers=ADMIN_PM)
    assert r.status_code == 201, r.text
    created = r.json()
    assert created["created_by"] == "admin" and not created["protected"]
    assert created["next_run_at"] == "2026-11-28T09:15:00Z"

    bad = await client.post(f"{BASE}/tasks", json={**body, "handler": "nope"}, headers=ADMIN_PM)
    assert bad.status_code == 422
    assert bad.json()["error"]["code"] == "unknown_handler"
    bad = await client.post(
        f"{BASE}/tasks", json={**body, "schedule_value": "soon"}, headers=ADMIN_PM
    )
    assert bad.status_code == 422
    bad = await client.post(
        f"{BASE}/tasks",
        json={**body, "schedule_kind": "cron", "schedule_value": "0 25 * * *"},
        headers=ADMIN_PM,
    )
    assert bad.status_code == 422
    bad = await client.post(
        f"{BASE}/tasks",
        json={**body, "schedule_kind": "once", "schedule_value": "2026-11-27T10:00:00+01:00"},
        headers=ADMIN_PM,
    )
    assert bad.status_code == 422

    r = await client.patch(
        f"{BASE}/tasks/{created['id']}", json={"schedule_value": "1h"}, headers=ADMIN_PM
    )
    assert r.status_code == 200, r.text
    assert r.json()["schedule_value"] == "1h"
    assert r.json()["next_run_at"] == "2026-11-28T10:00:00Z"
    r = await client.patch(
        f"{BASE}/tasks/{created['id']}", json={"enabled": False}, headers=ADMIN_PM
    )
    assert r.json()["enabled"] is False and r.json()["effective_next_run_at"] is None
    r = await client.post(
        f"{BASE}/tasks/{created['id']}/next-run",
        json={"at": "2026-11-28T10:30:00+01:00", "reason": "x"},
        headers=ADMIN_PM,
    )
    assert r.status_code == 409

    disabled = await client.get(f"{BASE}/tasks", params={"enabled": "false"}, headers=ADMIN_PM)
    assert [t["id"] for t in disabled.json()["items"]] == [created["id"]]
    seeded = await client.get(f"{BASE}/tasks", params={"created_by": "seed"}, headers=ADMIN_PM)
    assert sorted(t["name"] for t in seeded.json()["items"]) == sorted(name for name, *_ in SEED)

    guest = actor("guest", "g1", reservation_ids=["rsv-198d6c3f0eda"])
    assert (await client.get(f"{BASE}/tasks", headers=guest)).status_code == 403
    assert (await client.get(f"{BASE}/tasks/999999/runs", headers=ADMIN_PM)).status_code == 404


async def test_findings_and_device_report(app_client, monkeypatch):
    client, services = app_client
    use_coverage(monkeypatch)
    await startup_sweep(services)

    r = await client.get(f"{BASE}/findings", params={"check": "booking_overlap"}, headers=ADMIN_PM)
    assert r.status_code == 200, r.text
    (overlap,) = r.json()["items"]
    assert overlap["affected_stays"] == ["rsv-35d51096e409", "rsv-e4c67947410e"]
    assert overlap["city"] == "Berlin" and overlap["property_id"] == "prp-2907a8a99479"
    assert overlap["event_id"] and overlap["proof"]

    wien = (
        await client.get(
            f"{BASE}/findings", params={"city": "Wien", "limit": 200}, headers=ADMIN_PM
        )
    ).json()["items"]
    assert wien and all(f["city"] == "Wien" for f in wien)
    lindenhof = (
        await client.get(
            f"{BASE}/findings",
            params={"property": "prp-0efd576848a5", "limit": 200},
            headers=ADMIN_PM,
        )
    ).json()["items"]
    assert {"lock_health", "mailbox", "unanswered"} <= {f["check"] for f in lindenhof}
    later = await client.get(
        f"{BASE}/findings", params={"since": "2026-11-28T10:01:00+01:00"}, headers=ADMIN_PM
    )
    assert later.json()["items"] == []
    paged = (await client.get(f"{BASE}/findings", params={"limit": 5}, headers=ADMIN_PM)).json()
    assert len(paged["items"]) == 5 and paged["next_cursor"]

    r = await client.get(f"{BASE}/reports/devices", params={"limit": 50}, headers=ADMIN_PM)
    assert r.status_code == 200, r.text
    locks = {d["id"]: d for d in r.json()["items"]}
    assert len(locks) == 11
    l11 = locks["sml-a8eb8ee4c426"]
    assert (l11["name"], l11["unit_name"], l11["battery"], l11["flag"]) == (
        "Lindenhof 11",
        "Lindenhof Studio 11",
        9,
        "low_battery",
    )
    assert l11["next_arrival_at"] == "2026-11-28T14:00:00Z"  # 15:00 Berlin
    assert l11["status"] == "online" and l11["last_seen_at"]
    assert all(d["flag"] == "ok" for k, d in locks.items() if k != "sml-a8eb8ee4c426")
    gate = locks["sml-66f47d830895"]
    assert gate["unit_name"] is None and gate["next_arrival_at"]
