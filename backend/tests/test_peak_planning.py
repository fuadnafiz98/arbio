"""Field work shares the same persisted booking, worker and proof workflow."""

import asyncio
import json
from datetime import date, datetime
from itertools import combinations
from uuid import uuid4

import pytest
from conftest import ADMIN_OPS, ADMIN_PM, SERVICE, actor

from app.db.models import (
    planning_checkouts,
    planning_runs,
    planning_work,
    reservations,
    tickets,
    units,
    vendor_workers,
)
from app.db.session import Database
from app.events.worker import drain, process_one
from app.llm.types import ModelOutput
from app.planning.service import PlanDecision, lock_calendar
from app.replay.pack_loader import load_pack
from scripts.prepare_peak_planning_pack import (
    BALCONY,
    LOFT,
    WORK,
    WORK_ARRIVAL,
    WORK_CHECKOUT,
    prep,
)

pytestmark = pytest.mark.anyio

API = "/api/v1"
LOFT_CHECKOUT = "rsv-844fbcc19919"
PHOTO = b"\x89PNG\r\n\x1a\nfixture"


async def _plan(client, scope, *, key=None):
    response = await client.post(
        f"{API}/operations/plan/replan",
        headers={**ADMIN_OPS, **({"Idempotency-Key": key} if key else {})},
        json={"unit_ids": scope},
    )
    assert response.status_code == 200, response.text
    return response.json()


async def _read(client):
    response = await client.get(f"{API}/operations/plan", headers=ADMIN_OPS)
    assert response.status_code == 200, response.text
    return response.json()["items"]


def _item(rows, unit, kind):
    return next(row for row in rows if row["unit_id"] == unit and row["kind"] == kind)


async def _act(client, item, action, *, worker_id=None, **body):
    worker_id = worker_id if worker_id is not None else item["worker_id"]
    claims = actor(
        "vendor", f"worker:{worker_id}", vendor_id=item["vendor_id"], worker_id=worker_id
    )
    return await client.post(
        f"{API}/vendor/tickets/{item['ticket_id']}/{action}",
        headers=claims,
        json={"offer_generation": item["offer_generation"], **body},
    )


async def _checkout(client, stay, key):
    response = await client.post(
        f"{API}/events",
        headers=SERVICE,
        json={"kind": "checkout", "refs": {"reservation_id": stay}, "dedupe_key": key},
    )
    assert response.status_code in {200, 202}, response.text


async def _load(services, tmp_path):
    pack = tmp_path / "peak"
    prep(pack)
    await load_pack(services, pack)
    services.settings.upload_dir = tmp_path / "uploads"


async def test_checkout_repair_clean_and_ready_use_real_gates(app_client, tmp_path, monkeypatch):
    client, services = app_client
    await _load(services, tmp_path)
    prompts = []

    async def choose(tier, prompt, **kwargs):
        assert kwargs["purpose"] == "operations_plan"
        evidence = json.loads(prompt.turns[0].text)
        prompts.append(evidence)
        return ModelOutput(
            None,
            [],
            "scripted-peak-model",
            tier,
            data=PlanDecision(
                option_id="1", reason="Keep the accepted visit and protect both arrivals."
            ),
        )

    monkeypatch.setattr(services.llm, "ask", choose)
    first, retry = await asyncio.gather(
        _plan(client, [LOFT, WORK, BALCONY], key="same-admission"),
        _plan(client, [LOFT, WORK, BALCONY], key="same-admission"),
    )
    assert first["run_id"] == retry["run_id"]
    assert first["runs"][0]["model"] == "scripted-peak-model"
    assert prompts[0]["options"][0]["assignments"]

    rows = first["items"]
    repair = _item(rows, LOFT, "repair")
    clean = _item(rows, LOFT, "turnover")
    prearrival = _item(rows, LOFT, "prearrival")
    other = _item(rows, WORK, "turnover")
    aged = _item(rows, BALCONY, "neglected_work")
    assert repair["worker_name"] == "Sophie Wendt"
    assert not repair["vacancy_confirmed"] and repair["checkout_confirmed_at"] is None
    assert aged["vacancy_confirmed"] and aged["planned_start"]
    assert other["status"] == "accepted"
    assert clean["dependencies"] == [repair["ticket_id"]]
    assert clean["ticket_id"] in prearrival["dependencies"]

    assert (await _act(client, repair, "accept")).status_code == 200
    assert (await _act(client, clean, "accept")).status_code == 200
    assert (await _act(client, prearrival, "accept")).status_code == 200
    services.clock.reset(datetime.fromisoformat(repair["planned_start"]))
    occupied = await _act(client, repair, "start")
    assert occupied.status_code == 409
    assert occupied.json()["error"]["code"] == "vacancy_unconfirmed"

    await _checkout(client, LOFT_CHECKOUT, "verified-checkout")
    await drain(services)
    await _checkout(client, LOFT_CHECKOUT, "provider-retries-with-new-id")
    await drain(services)
    rows = await _read(client)
    repair = _item(rows, LOFT, "repair")
    assert (
        repair["vacancy_confirmed"] and repair["checkout_confirmed_at"] == repair["planned_start"]
    )
    started = await _act(client, repair, "start")
    assert started.status_code == 200, started.text
    assert started.json()["status"] == "in_progress"
    async with services.db.tx() as tx:
        assert (
            await tx.count(planning_checkouts, planning_checkouts.c.reservation_id == LOFT_CHECKOUT)
            == 1
        )
        assert await tx.count(planning_runs, planning_runs.c.trigger == "checkout_confirmed") == 1
        assert (await tx.get(reservations, LOFT_CHECKOUT))["lifecycle_state"] == "post_checkout"
        work = await tx.get(planning_work, repair["ticket_id"])
        assert (
            work["reserved_period"].lower.isoformat().replace("+00:00", "Z")
            == repair["planned_start"]
        )

    services.clock.reset(datetime.fromisoformat(clean["planned_start"]))
    no_proof = await _act(client, clean, "start")
    assert no_proof.status_code == 409
    assert no_proof.json()["error"]["code"] == "dependency_unproven"
    assert (await _act(client, repair, "done", note="Panel secured and checked.")).json()[
        "status"
    ] == "proven"
    await drain(services)
    clean = _item(await _read(client), LOFT, "turnover")
    result = await _act(client, clean, "start")
    assert result.status_code == 200, result.text
    assert (await _act(client, clean, "done", note="Cleaned the flat.")).json()[
        "status"
    ] == "done_claimed"

    services.clock.reset(datetime.fromisoformat(prearrival["planned_start"]))
    blocked = await _act(client, prearrival, "start")
    assert blocked.status_code == 409 and blocked.json()["error"]["code"] == "dependency_unproven"
    photo = await client.post(
        f"{API}/uploads",
        headers=actor(
            "vendor",
            f"worker:{clean['worker_id']}",
            vendor_id=clean["vendor_id"],
            worker_id=clean["worker_id"],
        ),
        files={"file": ("ready.png", PHOTO, "image/png")},
    )
    assert photo.status_code == 201
    assert (await _act(client, clean, "done", photos=[photo.json()["url"]])).json()[
        "status"
    ] == "proven"
    await drain(services)
    prearrival = _item(await _read(client), LOFT, "prearrival")
    note = "Entry, linens and the repaired panel checked."
    unstarted = await _act(client, prearrival, "done", note=note)
    assert unstarted.status_code == 409 and unstarted.json()["error"]["code"] == "work_not_started"
    checked = await _act(client, prearrival, "start")
    assert checked.status_code == 200, checked.text
    for generation in (None, prearrival["offer_generation"] - 1):
        stale = await _act(client, prearrival, "done", note=note, offer_generation=generation)
        assert stale.status_code == 409 and stale.json()["error"]["code"] == "assignment_changed"
    vendor_only = await client.post(
        f"{API}/vendor/tickets/{prearrival['ticket_id']}/done",
        headers=actor("vendor", "company-dispatch", vendor_id=prearrival["vendor_id"]),
        json={"offer_generation": prearrival["offer_generation"], "note": note},
    )
    assert vendor_only.status_code == 404
    for missing_note in (None, "  \n\t  "):
        missing = await _act(client, prearrival, "done", note=missing_note)
        assert missing.status_code == 422 and missing.json()["error"]["code"] == "proof_required"
    still_started = _item(await _read(client), LOFT, "prearrival")
    assert still_started["status"] == "in_progress"
    assert still_started["proof"] == [] and still_started["ready_at"] is None
    async with services.db.tx() as tx:
        active_work = await tx.get(planning_work, prearrival["ticket_id"])
        assert active_work["reserved_period"] is not None

    proof = await _act(client, prearrival, "done", note=f"  {note}\n")
    assert proof.json()["status"] == "proven"
    assert (await _act(client, prearrival, "done", note=note)).json()["status"] == "proven"
    await drain(services)
    ready = _item(await _read(client), LOFT, "prearrival")
    assert ready["status"] == "complete" and ready["ready_at"]
    assert len(ready["proof"]) == 1
    assert ready["proof"][0]["kind"] == "staff_note"
    assert ready["proof"][0]["note"] == note


async def test_worker_absence_scopes_redistribution_and_rejects_stale_offer(app_client, tmp_path):
    client, services = app_client
    await _load(services, tmp_path)
    original = await _plan(client, [LOFT, WORK, BALCONY])
    rows = original["items"]
    clean = _item(rows, WORK, "turnover")
    other_clean = _item(rows, LOFT, "turnover")
    aged = _item(rows, BALCONY, "neglected_work")
    assert clean["worker_id"] != other_clean["worker_id"]
    services.clock.reset(datetime.fromisoformat("2026-11-28T11:15:00+01:00"))
    await _checkout(client, WORK_CHECKOUT, "work-checkout")
    await drain(services)
    actor_header = actor(
        "vendor",
        f"worker:{clean['worker_id']}",
        vendor_id=clean["vendor_id"],
        worker_id=clean["worker_id"],
    )
    away = await client.post(
        f"{API}/vendor/time-off",
        headers=actor_header,
        json={
            "from": "2026-11-28T11:15:00+01:00",
            "to": "2026-11-28T18:00:00+01:00",
            "reason": "Unavailable",
        },
    )
    assert away.status_code == 201, away.text
    await drain(services)
    latest = await _read(client)
    moved = _item(latest, WORK, "turnover")
    assert moved["ticket_id"] == clean["ticket_id"]
    assert moved["worker_id"] == other_clean["worker_id"]
    assert moved["status"] == "offered"
    assert moved["offer_generation"] > clean["offer_generation"]
    assert datetime.fromisoformat(moved["planned_start"]) > datetime.fromisoformat(
        other_clean["planned_end"]
    )
    assert _item(latest, LOFT, "turnover") == other_clean
    assert _item(latest, BALCONY, "neglected_work") == aged

    async with services.db.tx() as tx:
        replacement = await tx.get(vendor_workers, moved["worker_id"])
        assert replacement["name"] == "Ana Popescu"
        changes = await tx.all(
            tx.select(planning_runs, planning_runs.c.trigger == "worker_unavailable")
        )
        assert len(changes) == 1 and changes[0]["unit_ids"] == [WORK]
    stale = await _act(client, {**moved, "offer_generation": clean["offer_generation"]}, "accept")
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "assignment_changed"
    old_worker = await _act(client, moved, "accept", worker_id=clean["worker_id"])
    assert old_worker.status_code in (403, 404, 409)
    accepted, duplicate = await asyncio.gather(
        _act(client, moved, "accept"),
        _act(client, moved, "accept"),
    )
    assert accepted.status_code == duplicate.status_code == 200
    assert duplicate.json()["status"] == "accepted"
    services.clock.set(datetime.fromisoformat(moved["planned_start"]))
    started = await _act(client, moved, "start")
    assert started.status_code == 200, started.text
    wrong_worker = await _act(
        client, moved, "done", worker_id=clean["worker_id"], note="Attempt the new offer"
    )
    assert wrong_worker.status_code == 404
    assert _item(await _read(client), WORK, "turnover")["status"] == "in_progress"


async def test_decline_and_earlier_arrival_replan_the_same_ticket(app_client, tmp_path):
    client, services = app_client
    await _load(services, tmp_path)
    plan = await _plan(client, [LOFT, WORK, BALCONY])
    original = _item(plan["items"], WORK, "turnover")
    loft = _item(plan["items"], LOFT, "turnover")
    decline = await _act(client, original, "decline", reason="Unable to make this visit")
    assert decline.status_code == 200, decline.text
    await drain(services)
    moved = _item(await _read(client), WORK, "turnover")
    assert moved["ticket_id"] == original["ticket_id"]
    assert moved["worker_id"] != original["worker_id"]
    assert moved["planned_start"] > loft["planned_end"]

    update = await client.post(
        f"{API}/events",
        headers=SERVICE,
        json={
            "kind": "booking.updated",
            "dedupe_key": "work-arrives-earlier",
            "refs": {"reservation_id": WORK_ARRIVAL, "check_in_time": "12:30"},
        },
    )
    assert update.status_code == 202, update.text
    await drain(services)
    current = await _read(client)
    blocked = _item(current, WORK, "turnover")
    assert blocked["ticket_id"] == original["ticket_id"]
    assert blocked["status"] == "blocked" and blocked["reason_code"] == "window_too_short"
    assert blocked["window_end"] == "2026-11-28T11:00:00Z"
    assert blocked["worker_id"] is None and blocked["planned_start"] is None
    assert _item(current, LOFT, "turnover") == loft

    repeated = await _plan(client, [WORK])
    assert _item(repeated["items"], WORK, "turnover")["ticket_id"] == original["ticket_id"]
    handovers = await client.get(
        f"{API}/tickets", headers=ADMIN_OPS, params={"type": "handover", "unit": WORK}
    )
    coverage = [
        ticket for ticket in handovers.json()["items"] if ticket["kind"] == "planning_capacity"
    ]
    assert len(coverage) == 1
    handover = coverage[0]
    assert handover["owner_ref"] == "central_ops"
    detail = await client.get(f"{API}/tickets/{handover['id']}", headers=ADMIN_OPS)
    brief = detail.json()["brief"]
    assert brief["lead_name"] == "Felix Brandt"
    assert "replan this flat" in brief["body"]
    assert brief["blockers"][0]["ticket_id"] == original["ticket_id"]

    endpoint = f"{API}/tickets/{handover['id']}/done"
    note = {"note": "Central Ops will confirm a later arrival with the channel manager."}
    assert (await client.post(endpoint, headers=ADMIN_PM, json=note)).status_code == 403
    completed = await client.post(endpoint, headers=ADMIN_OPS, json=note)
    assert completed.json()["status"] == "proven"
    await _plan(client, [WORK])
    async with services.db.tx() as tx:
        assert (
            await tx.count(
                tickets, tickets.c.kind == "planning_capacity", tickets.c.unit_id == WORK
            )
            == 1
        )

    # The revised arrival leaves time for the inspector's balcony job and travel.
    for check_in, key in (("12:35", "shorter-window"), ("16:30", "restored-window")):
        update = await client.post(
            f"{API}/events",
            headers=SERVICE,
            json={
                "kind": "booking.updated",
                "dedupe_key": key,
                "refs": {"reservation_id": WORK_ARRIVAL, "check_in_time": check_in},
            },
        )
        assert update.status_code == 202
        await drain(services)
    recovered = _item(await _read(client), WORK, "turnover")
    assert recovered["ticket_id"] == original["ticket_id"] and recovered["planned_start"]
    async with services.db.tx() as tx:
        coverage_history = await tx.all(
            tx.select(tickets, tickets.c.kind == "planning_capacity", tickets.c.unit_id == WORK)
        )
        assert {ticket["status"] for ticket in coverage_history} == {"proven", "cancelled"}, [
            (ticket["status"], ticket["brief"]["blockers"]) for ticket in coverage_history
        ]


async def test_empty_and_foreign_scope_never_call_model(app_client, tmp_path, monkeypatch):
    client, services = app_client
    await _load(services, tmp_path)

    async def unexpected_model(*args, **kwargs):
        pytest.fail("A scope without active planning work called the model")

    monkeypatch.setattr(services.llm, "ask", unexpected_model)
    empty = "unit-empty-calendar"
    other_org = Database(services.db.engine, uuid4())
    foreign_unit = f"unit-{other_org.org}"
    for db, unit_id in ((services.db, empty), (other_org, foreign_unit)):
        async with db.tx() as tx:
            await tx.insert(
                units,
                {
                    "resource_id": unit_id,
                    "pms_id": unit_id,
                    "name": "Vacant flat",
                    "slug": unit_id,
                    "raw": {},
                },
            )

    plan = await _plan(client, [empty])
    assert plan["items"] == []
    assert plan["runs"][0]["status"] == "no_change"
    assert plan["runs"][0]["model"] is None
    foreign = await client.post(
        f"{API}/operations/plan/replan", headers=ADMIN_OPS, json={"unit_ids": [foreign_unit]}
    )
    assert foreign.status_code == 404
    async with other_org.tx() as tx:
        assert await tx.count(planning_runs) == 0


async def test_model_outage_live_and_offline_runs_are_distinct(app_client, tmp_path, monkeypatch):
    client, services = app_client
    await _load(services, tmp_path)
    monkeypatch.setattr(
        services.llm, "model_for", lambda tier: "provider-model" if tier == 1 else None
    )

    async def unavailable(*args, **kwargs):
        raise TimeoutError("provider timed out")

    monkeypatch.setattr(services.llm, "_call", unavailable)
    monkeypatch.setattr(services.settings, "offline_policy", False)
    outage = await _plan(client, [LOFT])
    assert outage["runs"][0]["status"] == "needs_review"
    assert outage["runs"][0]["model"] is None
    assert "unavailable" in outage["runs"][0]["summary"]
    assert _item(outage["items"], LOFT, "repair")["planned_start"] is None

    async def provider_choice(tier, model, *args, **kwargs):
        return ModelOutput(
            None,
            [],
            model,
            tier,
            data=PlanDecision(option_id="1", reason="Protect today's arrival."),
        )

    monkeypatch.setattr(services.llm, "_call", provider_choice)
    live = await _plan(client, [LOFT])
    live_run = next(run for run in live["runs"] if run["id"] == live["run_id"])
    assert (live_run["status"], live_run["model"]) == ("applied", "provider-model")
    assert _item(live["items"], LOFT, "repair")["model"] == "provider-model"

    monkeypatch.setattr(services.llm, "_call", unavailable)
    monkeypatch.setattr(services.settings, "offline_policy", True)
    offline = await _plan(client, [LOFT])
    offline_run = next(run for run in offline["runs"] if run["id"] == offline["run_id"])
    assert (offline_run["status"], offline_run["model"]) == ("applied", "offline-policy")
    assert _item(offline["items"], LOFT, "repair")["model"] == "provider-model"


async def test_replan_rechecks_booking_after_model_selects(app_client, tmp_path, monkeypatch):
    client, services = app_client
    await _load(services, tmp_path)
    seen = []

    async def choose(tier, prompt, **kwargs):
        seen.append(json.loads(prompt.turns[0].text))
        if len(seen) == 1:
            booking = await client.post(
                f"{API}/events",
                headers=SERVICE,
                json={
                    "kind": "booking.updated",
                    "queue": "live",
                    "dedupe_key": "during-model-selection",
                    "refs": {"reservation_id": WORK_ARRIVAL, "arrival_date": "2026-12-02"},
                },
            )
            assert booking.status_code == 202
            assert await process_one(services, queue="live")
        return ModelOutput(
            None,
            [],
            "scripted-peak-model",
            tier,
            data=PlanDecision(option_id="1", reason="Select a slot from the updated calendar."),
        )

    monkeypatch.setattr(services.llm, "ask", choose)
    plan = await _plan(client, [WORK])
    assert len(seen) == 2
    assert any(job["kind"] == "prearrival" for job in seen[0]["work"])
    assert all(job["kind"] != "prearrival" for job in seen[1]["work"])
    assert _item(plan["items"], WORK, "prearrival")["status"] == "cancelled"


async def test_local_midnight_concurrent_replans_keep_nonoverlapping_assignments(
    app_client, tmp_path
):
    client, services = app_client
    await _load(services, tmp_path)
    async with services.db.tx() as tx:
        await lock_calendar(tx)
        for checkout in (LOFT_CHECKOUT, WORK_CHECKOUT):
            await tx.set(reservations, checkout, departure_date=date(2026, 11, 29))
        for arrival in ("rsv-7d4f21c4d58c", WORK_ARRIVAL):
            await tx.set(reservations, arrival, arrival_date=date(2026, 11, 29))

    services.clock.set(datetime.fromisoformat("2026-11-28T23:55:00+01:00"))
    before = await _plan(client, [LOFT, WORK])
    services.clock.set(datetime.fromisoformat("2026-11-29T00:05:00+01:00"))
    loft, work, whole = await asyncio.gather(
        _plan(client, [LOFT]), _plan(client, [WORK]), _plan(client, [WORK, LOFT])
    )
    assert all(item["unit_id"] == LOFT for item in loft["items"])
    assert all(item["unit_id"] == WORK for item in work["items"])
    for unit in (LOFT, WORK):
        original = _item(before["items"], unit, "turnover")
        current = _item(whole["items"], unit, "turnover")
        assert original["ticket_id"] == current["ticket_id"]
        assert original["offer_generation"] == current["offer_generation"]
        assert datetime.fromisoformat(current["planned_start"]).date() == date(2026, 11, 29)

    active = [
        row
        for row in whole["items"]
        if row["planned_start"] and row["status"] in {"accepted", "offered"}
    ]
    assert len(active) >= 4
    for left, right in combinations(active, 2):
        if left["unit_id"] == right["unit_id"] or left["worker_id"] == right["worker_id"]:
            assert (
                left["planned_end"] <= right["planned_start"]
                or right["planned_end"] <= left["planned_start"]
            )
