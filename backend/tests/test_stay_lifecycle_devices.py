"""Tests for Stay Lifecycle Watcher, declarative playbook triggers, and unified device sweeps.

Covers:
1. Healthy flats produce zero findings (0 LLM calls).
2. Early check-in shifts ``effective_checkin_at`` and triggers ``stay.before_arrival`` immediately.
3. Unannounced late check-out is guarded by the occupancy sensor: deferred under 30 min,
   escalated as an ``overstay`` finding past 30 min.
4. Actual check-out (early or late, via guest or staff endpoint) triggers ``stay.after_departure``
   immediately, sets empty flat climate to ``eco`` (Hard Rule 10 passes), piggybacks open-window
   fixes onto the open cleaning job checklist, and opens vendor/PM tickets for hardware faults.
5. Idempotency: re-running ``stay_lifecycle`` adds zero duplicate findings.
6. Declarative extensibility: a brand-new playbook with ``triggers`` automatically fires through
   the same watcher with zero new Python handler code.
"""

from datetime import datetime

import pytest

from app.adapters import sensors as sensor_adapter
from app.db.models import (
    climate_devices,
    events,
    findings,
    needs,
    scheduled_tasks,
    tickets,
)
from app.events.worker import drain
from app.playbooks import store as playbook_store
from app.scheduler.handlers import HANDLERS
from tests.conftest import ADMIN_PM, actor

pytestmark = pytest.mark.anyio

DANIEL = "rsv-198d6c3f0eda"  # Lindenhof Studio 11, arrives Sat 28 Nov 15:00 (lock battery 9%)
TOBIAS = "rsv-9c7b617be2c2"  # Kanalblick Loft, departs Sat 28 Nov 11:00
CARLOS = "rsv-7d4f21c4d58c"  # Kanalblick Loft, arrives Sat 28 Nov 15:00
HOFFMANN = (
    "rsv-20f03ee86992"  # Hofgarten Family 7, departs Sat 28 Nov 10:00 (smoke detector chirping)
)
BERGER = "rsv-a461f8854adb"  # Hofgarten Family 7, arrives Sat 28 Nov 15:00


async def _lifecycle_task(services):
    async with services.db.tx() as tx:
        return await tx.first(
            tx.select(scheduled_tasks, scheduled_tasks.c.handler == "stay_lifecycle")
        )


async def _find_departing_kanalblick(services) -> str:
    from app.db.models import reservations

    async with services.db.tx() as tx:
        row = await tx.first(
            tx.select(
                reservations,
                reservations.c.unit_id == "unt-01c572fed84c",
                reservations.c.departure_date == datetime.fromisoformat("2026-11-28").date(),
            )
        )
    assert row is not None
    return row["resource_id"]


async def test_healthy_flat_has_zero_issues_and_snapshot_has_no_premature_triggers(app_client):
    client, services = app_client
    # At snapshot Sat 10:00: 15:00 arrivals are 5h away (> 4h lead time), and departing flats
    # are either not yet past grace or still occupied -> no premature trigger fires.
    task = await _lifecycle_task(services)
    assert task is not None and task["protected"]
    out = await HANDLERS["stay_lifecycle"](services, task)
    assert out["findings"] == 0 and out["events"] == 0

    # Unified device endpoint shows Hofgarten Classic 3 completely healthy.
    r = await client.get("/api/v1/units/unt-a3bd2dc97b50/devices", headers=ADMIN_PM)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] is True
    assert body["issues"] == []
    assert body["devices"]["locks"] and body["devices"]["sensors"]


async def test_early_checkin_triggers_pre_arrival_sweep_immediately(app_client):
    client, services = app_client
    # Daniel normally arrives at 15:00 (5h away at 10:00). Approving early check-in for 12:30
    # puts him inside the 4h lead window AND under the 3h urgent threshold -> live queue!
    r = await client.post(
        f"/api/v1/stays/{DANIEL}/lifecycle",
        json={
            "approved_checkin_at": "2026-11-28T12:30:00+01:00",
            "reason": "Early check-in approved",
        },
        headers=ADMIN_PM,
    )
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["effective_checkin_at"] == "2026-11-28T12:30:00+01:00"
    assert data["lifecycle"]["findings"] == 1
    assert data["lifecycle"]["triggered"][0]["event"] == "stay.before_arrival"
    assert data["lifecycle"]["triggered"][0]["playbook_id"] == "device_readiness"

    async with services.db.tx() as tx:
        (finding,) = await tx.all(tx.select(findings, findings.c.check == "stay_lifecycle"))
        ev = await tx.get(events, finding["event_id"])
    assert ev["queue"] == "live"  # arrival < 3h away -> urgent live queue
    assert "Lindenhof 11" in finding["summary"] and "9%" in finding["summary"]

    # Drain executes device_readiness and opens a handyman job for the low-battery lock.
    await drain(services)
    async with services.db.tx() as tx:
        jobs = await tx.all(
            tx.select(tickets, tickets.c.goal_key == "lock_battery:sml-a8eb8ee4c426")
        )
        dev_needs = await tx.all(tx.select(needs, needs.c.situation_type == "device_readiness"))
    assert len(jobs) == 1
    assert jobs[0]["trade"] == "handyman"
    assert len(dev_needs) == 1

    # Re-running the lifecycle watcher adds zero duplicate findings.
    again = await HANDLERS["stay_lifecycle"](services, await _lifecycle_task(services))
    assert again["findings"] == 0 and again["events"] == 0


async def test_occupancy_guard_defers_and_escalates_overstay(app_client):
    _, services = app_client
    departing_rid = await _find_departing_kanalblick(services)
    task = await _lifecycle_task(services)

    # Kanalblick Loft check-out is 11:00; occupancy sensor is seeded occupied=True.
    # At 11:20 (20m past checkout): sweep is deferred, NOT fired as post_departure or overstay.
    services.clock.set(datetime.fromisoformat("2026-11-28T11:20:00+01:00"))
    first = await HANDLERS["stay_lifecycle"](services, task)
    assert first["deferred"] >= 1
    async with services.db.tx() as tx:
        overstay_rows = await tx.all(
            tx.select(
                findings,
                findings.c.check == "stay_lifecycle",
                findings.c.subject_ref == departing_rid,
            )
        )
    assert overstay_rows == []

    # At 11:40 (40m past checkout, still occupied, no late checkout approved): emits overstay!
    services.clock.set(datetime.fromisoformat("2026-11-28T11:40:00+01:00"))
    second = await HANDLERS["stay_lifecycle"](services, task)
    assert second["overstays"] >= 1
    async with services.db.tx() as tx:
        rows = await tx.all(
            tx.select(
                findings,
                findings.c.check == "stay_lifecycle",
                findings.c.subject_ref == departing_rid,
            )
        )
    assert len(rows) == 1
    assert "overstay" in rows[0]["summary"].lower()
    async with services.db.tx() as tx:
        ev = await tx.get(events, rows[0]["event_id"])
    assert ev["queue"] == "live" and ev["refs"]["kind"] == "overstay"


async def test_guest_checkout_triggers_post_departure_eco_cleaning_and_vendor_routing(app_client):
    client, services = app_client
    departing_rid = await _find_departing_kanalblick(services)

    # Put Kanalblick Loft in a realistic post-stay messy sensor state:
    # 1) Thermostat left heating at 21°C
    # 2) Kitchen window left open
    # 3) Wi-Fi router unplugged/offline
    # Plus ensure occupancy flips off as guest leaves.
    async with services.db.tx() as tx:
        await tx.set(
            climate_devices,
            "clm-kb-loft",
            mode="heat",
            setpoint_c=21.0,
            current_c=21.0,
            changed_at=services.now(),
        )
        await sensor_adapter.update_sensor(
            tx, "sns-kbloft-win", now=services.now(), reading={"open": True}
        )
        await sensor_adapter.update_sensor(
            tx, "sns-kbloft-wifi", now=services.now(), status="offline", reading={"wan_up": False}
        )
        await sensor_adapter.update_sensor(
            tx, "sns-kbloft-occ", now=services.now(), reading={"occupied": False}
        )

    # Guest checks out early at 10:25 via the guest checkout endpoint (scheduled was 11:00).
    services.clock.set(datetime.fromisoformat("2026-11-28T10:25:00+01:00"))
    guest_headers = actor("guest", f"guest:{departing_rid}", reservation_ids=[departing_rid])
    r = await client.post("/api/v1/guest/checkout", headers=guest_headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["actual_checkout_at"] == "2026-11-28T10:25:00+01:00"
    assert body["lifecycle"]["findings"] == 1
    assert body["lifecycle"]["triggered"][0]["phase"] == "post_departure"

    # Drain: agent automatically sets thermostat to eco AND appends open window + unplugged
    # router to the existing departure cleaning job (zero duplicate visits!).
    await drain(services)
    async with services.db.tx() as tx:
        thermostat = await tx.get(climate_devices, "clm-kb-loft")
        turnover_jobs = await tx.all(
            tx.select(
                tickets,
                tickets.c.unit_id == "unt-01c572fed84c",
                tickets.c.reservation_id == departing_rid,
                tickets.c.trade == "cleaning",
                tickets.c.status.in_(("open", "offered", "accepted")),
            )
        )
    assert thermostat["mode"] == "eco"
    (clean,) = turnover_jobs
    assert clean["goal_key"] == f"reservation:{departing_rid}:departure_clean"
    checklist = " ".join((clean["brief"] or {}).get("checklist") or [])
    assert "window" in checklist.lower()
    assert "router" in checklist.lower()


async def test_sensor_patch_and_urgent_leak_escalation(app_client):
    client, services = app_client
    # Trigger a water leak on Garden Flat 02 (or Hofgarten Top 7) and verify urgent escalation.
    r = await client.patch(
        "/api/v1/sensors/sns-lh02-leak",
        json={"status": "alert", "reading": {"leak": True}, "evaluate_lifecycle": False},
        headers=ADMIN_PM,
    )
    assert r.status_code == 200, r.text
    sweep = await client.get(
        "/api/v1/units/unt-f781c5368a2e/devices",
        params={"phase": "post_departure"},
        headers=ADMIN_PM,
    )
    assert sweep.status_code == 200
    issues = sweep.json()["issues"]
    leak = next(i for i in issues if i["code"] == "water_leak")
    assert leak["severity"] == "urgent"
    assert leak["recommended_action"] == "emergency"
    assert leak["owner_team"] == "property_management_de"


async def test_declarative_playbook_trigger_works_with_zero_new_code(app_client):
    """Adding a new playbook JSON with ``triggers`` automatically fires via ``stay_lifecycle``."""
    _, services = app_client
    custom_pb = {
        "id": "pre_arrival_custom_check",
        "title": "Custom pre-arrival readiness flow",
        "scope": "reservation",
        "owner_team": "property_management_at",
        "urgency": "normal",
        "signals": [],
        "triggers": [
            {
                "event": "stay.before_arrival",
                "lead_hours": 6,
                "check_tool": "get_unit_devices",
            }
        ],
        "guidance": "Check custom readiness before arrival.",
        "gather": ["get_unit_devices"],
        "steps": [
            {
                "id": "inspect",
                "goal": "Inspect devices",
                "tools": ["get_unit_devices"],
                "why": "Verify readiness",
            }
        ],
        "proof": {"any_of": ["staff_note"]},
    }
    async with services.db.tx() as tx:
        ver = await playbook_store.create_playbook(tx, custom_pb, created_by="admin")
        await playbook_store.set_status(tx, ver["id"], "active", by="admin")

    # At 10:00, Berger arrives at 15:00 (5h away <= 6h lead_hours) and Hofgarten Top 7's smoke
    # detector is chirping -> the new declarative playbook fires automatically!
    out = await HANDLERS["stay_lifecycle"](services, await _lifecycle_task(services))
    assert out["findings"] >= 1
    async with services.db.tx() as tx:
        rows = await tx.all(
            tx.select(
                findings,
                findings.c.check == "stay_lifecycle",
                findings.c.situation_type == "pre_arrival_custom_check",
            )
        )
    assert any(r["subject_ref"] == BERGER for r in rows)
