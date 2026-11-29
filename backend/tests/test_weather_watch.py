"""The weather check before arrival: forecast, finding, and what the agent does with it.

The fixture forecast has a cold snap over the demo weekend (Berlin −3 °C on Saturday
night, snow on Sunday; Vienna windy and icy on Sunday). At the snapshot (Sat 10:00):

- Kanalblick Loft (Berlin, slow floor heating, eco 16 °C) gets a guest at 15:00; the guest
  before leaves at 11:00. The agent schedules heating from 11:00, not earlier.
- Hofgarten Family 7 (Vienna, building central heating, no thermostat) gets a warm-up
  check for the Vienna Property Management team.
- Stadtbahn Studio (Vienna, storage heaters) gets a guest on Sunday 15:00. Heating is
  scheduled from the 10:00 check-out, and the guest is told when it will be fully warm.
"""

from datetime import datetime, timedelta

import pytest

from app.adapters import climate as climate_adapter
from app.agent.session import ensure
from app.cases.service import ensure_case
from app.db.models import cases, climate_devices, events, findings, messages, needs, tickets
from app.events.worker import drain
from app.integrations import weather
from app.scheduler.handlers import HANDLERS
from app.tools.registry import ToolCtx, registry

pytestmark = pytest.mark.anyio

KANAL_LOFT = "rsv-7d4f21c4d58c"
FAMILY_7 = "rsv-a461f8854adb"
STADTBAHN = "rsv-640448e63676"
DANIEL = "rsv-198d6c3f0eda"


async def _ctx(services, reservation_id: str) -> ToolCtx:
    async with services.db.tx() as tx:
        case, _ = await ensure_case(tx, services, reservation_id=reservation_id)
        session = await ensure(tx, "case", case["id"])
    return ToolCtx(services=services, session=session, case=case)


async def _call(services, ctx: ToolCtx, name: str, **raw) -> dict:
    tool = registry.get(name)
    args = registry.validate(name, raw)
    async with services.db.tx() as tx:
        return await tool.run(ctx, tx, args)


async def _task(services):
    from app.db.models import scheduled_tasks

    async with services.db.tx() as tx:
        return await tx.first(
            tx.select(scheduled_tasks, scheduled_tasks.c.handler == "weather_watch")
        )


def test_assess_reads_signals():
    days = [
        {
            "date": "2026-11-28",
            "min_c": -3,
            "max_c": 2,
            "precip_mm": 0.4,
            "snow_cm": 0,
            "gust_kmh": 30,
        },
        {
            "date": "2026-11-29",
            "min_c": -5,
            "max_c": 0,
            "precip_mm": 3,
            "snow_cm": 4,
            "gust_kmh": 40,
        },
    ]
    out = weather.assess(days)
    assert {"cold", "frost", "ice", "snow"} <= set(out["signals"])
    assert out["min_c"] == -5
    mild = weather.assess([{"min_c": 9, "max_c": 14, "precip_mm": 2, "gust_kmh": 20}])
    assert mild["signals"] == []
    assert weather.assess([])["signals"] == []


def test_temperature_model():
    start = datetime.fromisoformat("2026-11-28T10:00:00+01:00")
    floor = {
        "current_c": 16.0,
        "changed_at": start,
        "mode": "heat",
        "setpoint_c": 21.0,
        "rate_c_per_h": 0.6,
    }
    assert climate_adapter.temperature_at(floor, start + timedelta(hours=5)) == 19.0
    assert climate_adapter.temperature_at(floor, start + timedelta(hours=20)) == 21.0
    eco = {**floor, "mode": "eco"}
    assert climate_adapter.temperature_at(eco, start + timedelta(hours=5)) == 16.0
    assert climate_adapter.ready_at(floor, 20.0, start) == start + timedelta(hours=4 / 0.6)


async def test_check_finds_cold_arrivals_once(app_client):
    _, services = app_client
    task = await _task(services)
    assert task is not None and task["protected"]
    first = await HANDLERS["weather_watch"](services, task)
    assert first["findings"] >= 3
    async with services.db.tx() as tx:
        rows = await tx.all(tx.select(findings, findings.c.check == "weather_watch"))
    stays = {r["subject_ref"] for r in rows}
    assert {KANAL_LOFT, FAMILY_7, STADTBAHN} <= stays
    loft = next(r for r in rows if r["subject_ref"] == KANAL_LOFT)
    assert "cold" in loft["summary"] and "floor heating" in loft["summary"]
    # Same forecast, same signals: nothing new.
    again = await HANDLERS["weather_watch"](services, task)
    assert again == {"events": 0, "findings": 0}


async def test_check_is_quiet_when_weather_is_off(app_client, monkeypatch):
    _, services = app_client
    monkeypatch.setattr(services.settings, "weather_mode", "off")
    out = await HANDLERS["weather_watch"](services, await _task(services))
    assert out["findings"] == 0


async def test_get_climate_says_when_to_start(app_client):
    _, services = app_client
    ctx = await _ctx(services, STADTBAHN)
    out = await _call(services, ctx, "get_climate")
    assert out["building_runs_heating"] is False
    (device,) = out["devices"]
    assert device["kind"] == "storage_heater"
    # 15 °C to 21 °C at 0.8 °C/h is 7.5 hours before 15:00, but the guest before
    # stays until 10:00 on Sunday: their thermostat is theirs until then.
    assert out["flat_free_from"] == "2026-11-29T10:00:00+01:00"
    assert device["heat_from"] == "2026-11-29T10:00:00+01:00"
    assert out["ready_for_arrival"] is False
    family = await _call(services, await _ctx(services, FAMILY_7), "get_climate")
    assert family["devices"] == [] and family["building_runs_heating"] is True


async def test_set_climate_schedules_and_undoes(app_client):
    _, services = app_client
    ctx = await _ctx(services, STADTBAHN)
    out = await _call(
        services,
        ctx,
        "set_climate",
        mode="heat",
        setpoint_c=21,
        start_at="2026-11-29T07:00:00+01:00",
        reason="cold snap",
    )
    assert out["device"]["mode"] == "eco"  # not yet
    assert out["device"]["scheduled"]["mode"] == "heat"
    assert out["ready_at"] <= "2026-11-29T15:00:00+01:00"
    again = await _call(services, ctx, "get_climate")
    assert again["ready_for_arrival"] is True
    async with services.db.tx() as tx:
        await climate_adapter.restore(tx, out["_undo"]["restore_climate"][0], services.now())
        row = await tx.get(climate_devices, "clm-sb-studio")
    assert row["scheduled"] is None and row["mode"] == "eco"


async def test_setpoint_and_capability_limits(app_client):
    from app.tools.registry import ToolError

    _, services = app_client
    ctx = await _ctx(services, KANAL_LOFT)
    with pytest.raises(ToolError, match="between"):
        await _call(services, ctx, "set_climate", mode="heat", setpoint_c=28, reason="sauna")
    with pytest.raises(ToolError, match="cannot cool"):
        await _call(services, ctx, "set_climate", mode="cool", setpoint_c=24, reason="heat")
    with pytest.raises(ToolError, match="no smart thermostat"):
        await _call(
            services, await _ctx(services, FAMILY_7), "set_climate", mode="heat", reason="cold"
        )


async def test_hard_rule_keeps_off_an_occupied_flat(app_client):
    from app.gate import hard_rules

    _, services = app_client
    # The next guest of Kanalblick Loft may not change it while this one is in.
    ctx = await _ctx(services, KANAL_LOFT)
    args = registry.validate(
        "set_climate",
        {
            "mode": "heat",
            "setpoint_c": 21,
            "start_at": "2026-11-28T16:00:00+01:00",
            "reason": "test",
        },
    )
    async with services.db.tx() as tx:
        own = await hard_rules.check(ctx, tx, "set_climate", args)
    assert own.refuse is None
    other = ToolCtx(services=services, session=ctx.session, case=None)
    args = registry.validate(
        "set_climate",
        {
            "unit_id": "unt-01c572fed84c",
            "mode": "off",
            "start_at": "2026-11-29T12:00:00+01:00",
            "reason": "test",
        },
    )
    async with services.db.tx() as tx:
        res = await hard_rules.check(other, tx, "set_climate", args)
    assert res.rule == 10


async def test_agent_warms_the_flat_and_tells_the_guest(app_client):
    _, services = app_client
    await HANDLERS["weather_watch"](services, await _task(services))
    await drain(services)
    async with services.db.tx() as tx:
        loft = await tx.get(climate_devices, "clm-kb-loft")
        studio = await tx.get(climate_devices, "clm-sb-studio")
        warm_up = await tx.all(
            tx.select(tickets, tickets.c.goal_key == f"weather:{FAMILY_7}:warm_up")
        )
        weather_needs = await tx.all(tx.select(needs, needs.c.situation_type == "weather_prep"))
        # The case closes once its need is met, so look it up rather than open a new one.
        studio_cases = [
            c["id"] for c in await tx.all(tx.select(cases, cases.c.reservation_id == STADTBAHN))
        ]
        told = await tx.all(
            tx.select(
                messages,
                messages.c.case_id.in_(studio_cases),
                messages.c.direction == "out",
            )
        )
        finding_events = await tx.count(events, events.c.kind == "finding")
    # The loft's last guest leaves at 11:00: its slow floor heating starts then, not now.
    assert loft["mode"] == "eco"
    assert loft["scheduled"]["mode"] == "heat" and loft["scheduled"]["setpoint_c"] == 21
    assert loft["scheduled"]["start_at"] == "2026-11-28T11:00:00+01:00"
    # Storage heaters for Sunday 15:00: from the 10:00 check-out, not running yet.
    assert studio["mode"] == "eco"
    assert studio["scheduled"]["start_at"] == "2026-11-29T10:00:00+01:00"
    # No thermostat in Vienna's building-heated flat: a person checks it.
    assert len(warm_up) == 1
    assert warm_up[0]["owner_ref"] == "property_management_at"
    assert warm_up[0]["type"] == "job" and warm_up[0]["proof_type"] == "reading"
    # The studio's guest is told it warms slowly, and on which day the snow comes.
    text = " ".join(m["text"] or "" for m in told)
    assert "fully warm by about 16:15" in text
    assert "Snow is forecast in Wien on Sunday" in text
    by_case = {n["case_id"]: n for n in weather_needs}
    assert len(by_case) == len(weather_needs)  # one need per stay
    assert finding_events >= 3
