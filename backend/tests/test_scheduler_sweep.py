"""The startup sweep over the pack (plan sections 12, 18 and 21).

Every protected check runs once at the snapshot (Sat 28.11.2026 10:00) and finds the
problems older than the first event. Running it twice adds nothing.
"""

import json
import re
import sys
import types

import pytest

from app.api.deps import jsonable
from app.db.models import emails, events, findings, promises, reports, tickets
from app.scheduler.handlers import startup_sweep

pytestmark = pytest.mark.anyio

SEEDED = {
    "booking_overlap",
    "lock_health",
    "unanswered",
    "mailbox",
    "commitments",
    "promises_due",
    "queue_wait",
    "vendor_coverage",
    "fault_impacts",
    "operating_lesson_review",
    "operations_plan",
    "weather_watch",
}


def use_coverage(monkeypatch) -> None:
    """``app.vendors.coverage`` is written alongside; stand in for it if it is missing."""
    try:
        import app.vendors.coverage  # noqa: F401
    except ImportError:
        fake = types.ModuleType("app.vendors.coverage")

        async def coverage(tx, services, from_, to):
            return [
                {
                    "trade": "locksmith",
                    "city": "Berlin",
                    "status": "none",
                    "vendor_ids": [],
                    "detail": "No locksmith on file",
                },
                {
                    "trade": "heating",
                    "city": "Berlin",
                    "status": "emergency_only",
                    "vendor_ids": [1],
                    "detail": "Emergency rate until Monday",
                },
                {
                    "trade": "locksmith",
                    "city": "Wien",
                    "status": "none",
                    "vendor_ids": [],
                    "detail": "No locksmith on file",
                },
                {
                    "trade": "cleaning",
                    "city": "Wien",
                    "status": "regular",
                    "vendor_ids": [6],
                    "detail": "",
                },
            ]

        fake.coverage = coverage
        monkeypatch.setitem(sys.modules, "app.vendors.coverage", fake)


async def _rows(services, table, *where, order=None):
    async with services.db.tx() as tx:
        stmt = tx.select(table, *where)
        return await tx.all(stmt.order_by(order if order is not None else table.c[0]))


async def _snapshot(services) -> dict[str, int]:
    async with services.db.tx() as tx:
        return {
            "findings": await tx.count(findings),
            "events": await tx.count(events),
            "tickets": await tx.count(tickets, tickets.c.type == "handover"),
            "promises": await tx.count(promises),
            "reports": await tx.count(reports),
        }


async def _event_for(services, finding) -> dict:
    assert finding["event_id"] is not None, finding["summary"]
    async with services.db.tx() as tx:
        ev = await tx.get(events, finding["event_id"])
    assert ev["kind"] == "finding" and ev["status"] == "queued"
    assert ev["refs"]["check"] == finding["check"]
    assert ev["refs"]["finding_id"] == finding["id"]
    return ev["refs"]


async def test_startup_sweep_finds_the_old_problems(app_client, monkeypatch):
    _, services = app_client
    use_coverage(monkeypatch)
    ran = await startup_sweep(services)
    assert {r["task"] for r in ran} == SEEDED
    assert not [r for r in ran if r["outcome"].startswith("error")], ran

    # Thursday's double booking: Kanalblick Work and Stay, 4 and 5 December, both paid.
    (overlap,) = await _rows(services, findings, findings.c.check == "booking_overlap")
    assert overlap["subject_ref"] == "unt-467bd4d4d64f"
    assert overlap["severity"] == 90
    refs = await _event_for(services, overlap)
    assert refs["unit_id"] == "unt-467bd4d4d64f"
    # Older booking first: Mei Tanaka booked on 12 Nov, Robert Kline on 26 Nov.
    assert refs["reservation_ids"] == ["rsv-35d51096e409", "rsv-e4c67947410e"]
    assert refs["nights"] == ["2026-12-04", "2026-12-05"]
    assert refs["both_paid"] is True
    assert refs["situation_type"] == "double_booking_move"

    # Lindenhof 11 at 9 %, Daniel arriving today; the key box code is conflicting.
    (lock,) = await _rows(services, findings, findings.c.check == "lock_health")
    refs = await _event_for(services, lock)
    assert refs["lock_id"] == "sml-a8eb8ee4c426"
    assert refs["unit_id"] == "unt-04d1cfc2733a"
    assert refs["battery"] == 9
    assert refs["status"] == "online"
    assert refs["next_reservation_id"] == "rsv-198d6c3f0eda"
    assert refs["arrival_at"] == "2026-11-28T15:00:00+01:00"
    assert refs["situation_type"] == "lock_battery_low"
    conflicts = {c["attribute"]: c for c in refs["conflicting_credentials"]}
    assert conflicts["backup_key_code"]["handle"] == "{{cred:unt-04d1cfc2733a:backup_key}}"
    assert conflicts["backup_key_code"]["fact_id"]
    (report,) = await _rows(services, reports, reports.c.kind == "devices")
    assert (report["period"], report["property_id"]) == ("2026-11-28", "prp-0efd576848a5")
    assert [i["lock_id"] for i in report["items"]] == ["sml-a8eb8ee4c426"]
    flagged = services.bus.recent("device.flagged")
    assert flagged and flagged[-1].audience.property_ids == ("prp-0efd576848a5",)

    # The mailbox: building work in the front building, the door code at Am Kanalbogen.
    mail = {
        r["dedupe_key"].split(":", 1)[1]: r
        for r in await _rows(services, findings, findings.c.check == "mailbox")
    }
    work = await _event_for(services, mail["9acba215-6b9d-4140-afae-b387688639c7"])
    assert work["kind"] == "planned_work"
    assert work["situation_type"] == "building_outage"
    assert (work["scope_type"], work["scope_id"]) == ("building", "bld-c4dd6b9eba2c")
    assert work["property_id"] == "prp-0efd576848a5"
    assert work["effective_from"] == "2026-11-28T08:00:00+01:00"
    assert work["effective_to"] == "2026-11-28T16:00:00+01:00"
    assert work["source"].startswith("email from HV Brandl, 20.11.2026")
    assert "no hot water and no heating" in work["summary"]
    code = await _event_for(services, mail["809c7b4d-424e-4c9c-a73a-828c40769c48"])
    assert code["kind"] == "access_change"
    assert code["situation_type"] == "planned_change"
    assert (code["scope_type"], code["scope_id"]) == ("property", "prp-2907a8a99479")
    assert code["effective_from"] == "2026-12-01T00:00:00+01:00"
    quote = mail["521d6787-9c6b-4b4b-a3f9-3f61714bd89f"]
    assert quote["event_id"] is None  # an owner decision later; no session is woken
    assert "4,380.00 EUR" in quote["summary"]
    noise = await _event_for(services, mail["0c68605f-8d65-4806-a1b4-3efcace2cf91"])
    assert (noise["kind"], noise["situation_type"]) == ("complaint", "default_unknown")
    assert noise["scope_id"] == "unt-f7264edf7620"  # Top 12, the penthouse
    assert noise["reservation_id"] == "rsv-7cb7747f20b4"  # in the flat that night
    status = {r["id"]: r["status"] for r in await _rows(services, emails)}
    assert status["ffca3b9c-85f8-46aa-a6c0-845f6d24daf8"] != "handled"  # the invoice
    assert sum(s == "handled" for s in status.values()) == 4

    # Owen Garrity: promised in November that someone would get in touch, nobody did.
    owen = [
        r
        for r in await _rows(services, findings, findings.c.check == "commitments")
        if r["affected_stays"] == ["rsv-4008fed7aa7f"]
    ]
    assert len(owen) == 1
    refs = await _event_for(services, owen[0])
    assert refs["reservation_id"] == "rsv-4008fed7aa7f"
    assert refs["situation_type"] == "compensation_request"
    assert refs["made_at"] == "2026-11-12T12:45:00+01:00"
    promise = (await _rows(services, promises, promises.c.id == refs["promise_id"]))[0]
    assert promise["status"] == "broken"
    assert "get in touch" in refs["promise_text"]

    # Unanswered: 16 conversations where the guest wrote last (or only an automatic
    # reply followed). Three are dropped: two thank-yous (Lucas Martin, Reto Brunner)
    # and a check-in question from a stay that ended (Marie Lange). All 13 left are past
    # their first-reply deadline at 10:00. Owen counts: his "Bye" of 14 November was
    # never answered, so his clock runs from then.
    unanswered = await _rows(services, findings, findings.c.check == "unanswered")
    stays = {r["affected_stays"][0] for r in unanswered}
    assert len(unanswered) == 13
    assert stays == {
        "rsv-4008fed7aa7f",  # Owen Garrity
        "rsv-c3c3c18f9dec",  # Henrik Lund
        "rsv-42e3c5922f83",  # Arjun Mehta
        "rsv-20f03ee86992",  # Markus Hoffmann
        "rsv-3a2725a885d0",  # Chloé Laurent
        "rsv-7cb7747f20b4",  # Rhys Pendlebury
        "rsv-02979f46a940",  # Camille Moreau
        "rsv-3eeb36b503f1",  # Anna Zielińska
        "rsv-a461f8854adb",  # Emma Berger
        "rsv-7d4f21c4d58c",  # Carlos Medina
        "rsv-198d6c3f0eda",  # Daniel Okafor
        "rsv-0a334b7e3d49",  # Laura Bianchi
        "rsv-972e641d2606",  # Julia Brenner
    }
    for r in unanswered:
        refs = await _event_for(services, r)
        assert refs["reservation_id"] == r["affected_stays"][0]
        assert refs["last_message_id"] and refs["deadline_at"]
        assert refs["situation_type"] is None

    # Vendor coverage: one hand-over ticket per city with a gap, owned by its PM team.
    handovers = await _rows(services, tickets, tickets.c.type == "handover")
    by_key = {t["goal_key"]: t for t in handovers}
    gap_findings = await _rows(services, findings, findings.c.check == "vendor_coverage")
    gap_cities = {f["city"] for f in gap_findings}
    assert gap_cities
    for city in gap_cities:
        ticket = by_key[f"coverage:{city}:2026-11-28"]
        assert ticket["owner_type"] == "team"
        assert (
            ticket["owner_ref"]
            == {
                "Berlin": "property_management_de",
                "Wien": "property_management_at",
            }[city]
        )
        assert ticket["title"] == "Vendor coverage gaps, next 72 hours"
        assert ticket["brief"]["gaps"] and ticket["brief"]["body"]
    assert all(f["event_id"] is None for f in gap_findings)

    # No known code or password reached what the sweep wrote (section 28, credentials).
    from tests.test_pack_load import known_values

    values = known_values()
    leaks = []
    async with services.db.tx() as tx:
        for table in (events, findings, reports, promises, tickets):
            for row in await tx.all(tx.select(table)):
                # Text only: numeric ids grow in a shared test database and may equal a code.
                values_only = {
                    k: v for k, v in jsonable(dict(row)).items() if not isinstance(v, int | float)
                }
                text = json.dumps(values_only, ensure_ascii=False, default=str)
                leaks += [
                    (table.name, v)
                    for v in values
                    if re.search(r"(?<![\w])" + re.escape(v) + r"(?![\w])", text)
                ]
    assert leaks == []


async def test_sweep_twice_adds_nothing(app_client, monkeypatch):
    _, services = app_client
    use_coverage(monkeypatch)
    await startup_sweep(services)
    first = await _snapshot(services)
    assert first["findings"] > 20 and first["events"] > 15
    again = await startup_sweep(services)
    assert all(r["findings"] == 0 and r["events"] == 0 for r in again), again
    assert await _snapshot(services) == first


async def test_checks_return_to_their_base_schedule_after_the_sweep(app_client, monkeypatch):
    _, services = app_client
    use_coverage(monkeypatch)
    await startup_sweep(services)
    from app.db.models import scheduled_tasks

    tasks = {t["name"]: t for t in await _rows(services, scheduled_tasks)}
    assert all(t["override_next_run_at"] is None for t in tasks.values())
    assert tasks["lock_health"]["next_run_at"].isoformat() == "2026-11-28T11:00:00+00:00"
    assert tasks["booking_overlap"]["next_run_at"].isoformat() == "2026-11-29T06:00:00+00:00"
    assert all(t["run_count"] == 1 and t["enabled"] for t in tasks.values())


@pytest.mark.parametrize("background", [False, True])
async def test_advance_can_leave_background_findings_to_their_workers(app_client, background):
    from app.events.envelope import EventIn
    from app.events.queue import enqueue
    from app.replay import sim
    from tests.conftest import actor

    client, services = app_client
    r = await client.post(
        "/api/v1/guest/messages",
        json={"text": "What time is check-in?"},
        headers=actor("guest", "g", reservation_ids=["rsv-03585cf0370c"]),
    )
    assert r.status_code == 202, r.text
    async with services.db.tx() as tx:
        finding, _ = await enqueue(
            tx,
            services,
            EventIn(kind="finding", refs={}, text="sweep", dedupe_key=f"sweep:{background}"),
        )
    if background:
        await sim.advance(services, by_minutes=1)  # the default drains both queues
    else:
        await sim.advance(services, by_minutes=1, background=False)
    async with services.db.tx() as tx:
        guest = await tx.get(events, r.json()["event_id"])
        left = await tx.get(events, finding)
    assert guest["status"] == "done", guest["error"]
    assert (left["status"] == "queued") is not background


async def test_unanswered_waits_while_the_live_turn_is_still_working(app_client):
    from app.db.models import scheduled_tasks
    from app.events.envelope import EventIn
    from app.events.queue import enqueue
    from app.scheduler.handlers import HANDLERS

    _, services = app_client
    henrik = "rsv-c3c3c18f9dec"  # wrote last and is past his reply deadline
    async with services.db.tx() as tx:
        eid, _ = await enqueue(
            tx,
            services,
            EventIn(
                kind="guest_message",
                at=services.now(),
                source="guest",
                refs={"reservationResourceId": henrik},
                text="Hello? Anyone there?",
                dedupe_key="t:henrik-live",
            ),
        )
        await tx.set(events, eid, status="processing")
        task = await tx.first(tx.select(scheduled_tasks, scheduled_tasks.c.name == "unanswered"))
    await HANDLERS["unanswered"](services, task)
    mine = [
        r
        for r in await _rows(services, findings, findings.c.check == "unanswered")
        if r["affected_stays"] == [henrik]
    ]
    assert len(mine) == 0
