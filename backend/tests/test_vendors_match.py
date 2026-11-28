"""Vendor choice on the pack (plan sections 18 and 28): filters, ranking, gaps, coverage."""

from datetime import datetime, timedelta

import pytest
from sqlalchemy.dialects.postgresql import Range

from app.db.models import vendor_time_off, vendors
from app.vendors import store
from app.vendors.availability import free_in_window
from app.vendors.coverage import coverage
from app.vendors.match import find_vendors, vendor_problems
from app.vendors.stats import stats

pytestmark = pytest.mark.anyio

SAT_10 = datetime.fromisoformat("2026-11-28T10:00:00+01:00")
SAT_20 = datetime.fromisoformat("2026-11-28T20:00:00+01:00")
STUDIO_11 = "unt-04d1cfc2733a"  # Lindenhof Studio 11, Berlin
LOFT_31 = "unt-a80ad179fd0b"  # Lindenhof Loft 31, Berlin
STADTBAHN = "unt-cab3955b7c25"  # Stadtbahn Studio, Wien


async def vendor_id(tx, name: str) -> int:
    row = await tx.first(tx.select(vendors, vendors.c.name == name))
    assert row is not None, name
    return row["id"]


async def match(tx, services, trade, skills, unit, **kw):
    return await find_vendors(
        tx,
        services,
        trade=trade,
        skills=skills,
        unit_id=unit,
        window_from=kw.pop("window_from", SAT_10),
        window_to=kw.pop("window_to", SAT_20),
        **kw,
    )


def names(result) -> list[str]:
    return [c["name"] for c in result["candidates"]]


async def add_handyman(tx, name: str, weekdays: list[int]) -> int:
    row = await store.create_vendor(
        tx,
        {
            "name": name,
            "languages": ["de", "en"],
            "contacts": [{"type": "phone", "value": "+49 30 000000"}],
            "base_city": "Berlin",
            "services": [{"trade": "handyman", "skills": ["lock_batteries"]}],
            "areas": [{"city": "Berlin"}],
            "hours": [{"weekdays": weekdays, "from": "08:00", "to": "20:00"}],
        },
    )
    return row["id"]


async def test_battery_job_goes_to_field_ops_berlin(app_client):
    _, services = app_client
    async with services.db.tx() as tx:
        result = await match(tx, services, "handyman", ["lock_batteries"], STUDIO_11)
    first = result["candidates"][0]
    assert first["name"] == "Arbio Field Ops Berlin"
    assert first["internal"] is True
    assert first["availability"]["mode"] == "regular"
    assert first["availability"]["price_note"] == "on call this weekend"
    assert "Arbio Field Ops Vienna" not in names(result)
    assert result["gaps"] == []
    assert any("Arbio's own team" in r for r in first["reasons"])


async def test_heating_goes_to_kowalczyk_at_the_emergency_rate(app_client):
    _, services = app_client
    async with services.db.tx() as tx:
        result = await match(tx, services, "heating", ["gas_boiler"], LOFT_31)
    assert names(result) == ["Haustechnik Kowalczyk"]  # Wagner is in Vienna
    k = result["candidates"][0]
    assert k["availability"]["mode"] == "emergency"
    assert k["availability"]["callout_eur"] == 180
    assert k["availability"]["next_regular"] == "2026-11-30T07:00:00+01:00"
    assert k["availability"]["earliest"] == "2026-11-28T10:00:00+01:00"
    assert k["history"]["in_this_unit"] == 1
    assert k["history"]["last_in_this_unit"] == "2026-11-12"
    assert k["history"]["jobs_done"] == 1
    assert any("12 November" in r for r in k["reasons"])
    assert any("180 EUR" in r for r in k["reasons"])


async def test_no_locksmith_in_either_city_is_a_gap(app_client):
    _, services = app_client
    async with services.db.tx() as tx:
        berlin = await match(tx, services, "locksmith", [], STUDIO_11)
        vienna = await match(tx, services, "locksmith", [], STADTBAHN)
    for result, city in ((berlin, "Berlin"), (vienna, "Wien")):
        assert result["candidates"] == []
        assert result["gaps"][0]["trade"] == "locksmith"
        assert result["gaps"][0]["city"] == city
        assert result["gaps"][0]["reason"] == "no active vendor"


async def test_paused_candidate_and_incomplete_vendors_are_never_returned(app_client):
    _, services = app_client
    async with services.db.tx() as tx:
        field_ops = await vendor_id(tx, "Arbio Field Ops Berlin")
        kunz = await vendor_id(tx, "Malermeister Kunz")
        candidate = await add_handyman(tx, "Schlüsseldienst Kandidat", [1, 2, 3, 4, 5, 6, 7])
        await tx.set(vendors, candidate, status="candidate")
        await tx.set(vendors, field_ops, status="paused")
        result = await match(tx, services, "handyman", ["lock_batteries"], STUDIO_11)
        painting = await match(tx, services, "painting", ["anti_mould"], STUDIO_11)
        assert await vendor_problems(tx, field_ops, "handyman", STUDIO_11) == ["not_active"]
        assert await vendor_problems(tx, candidate, "handyman", STUDIO_11) == ["not_active"]
        assert "not_active" in await vendor_problems(tx, kunz, "painting", STUDIO_11)
    assert result["candidates"] == []
    assert result["gaps"][0]["reason"] == "no active vendor"
    assert "paused" in result["gaps"][0]["detail"]
    assert painting["candidates"] == []
    assert "Malermeister Kunz is incomplete" in painting["gaps"][0]["detail"]


async def test_never_a_vendor_outside_the_flat_city(app_client):
    _, services = app_client
    async with services.db.tx() as tx:
        vienna = await match(tx, services, "handyman", [], STADTBAHN)
        berlin_clean = await match(tx, services, "cleaning", ["towels"], STUDIO_11)
        vienna_clean = await match(tx, services, "cleaning", ["towels"], STADTBAHN)
        field_ops = await vendor_id(tx, "Arbio Field Ops Berlin")
        assert await vendor_problems(tx, field_ops, "handyman", STADTBAHN) == ["outside_area"]
        assert await vendor_problems(tx, field_ops, "handyman", STUDIO_11) == []
        assert await vendor_problems(tx, field_ops, "heating", STUDIO_11) == ["no_trade"]
    assert names(vienna) == ["Arbio Field Ops Vienna"]
    assert vienna["candidates"][0]["availability"]["mode"] == "later"  # not on weekends
    assert vienna["candidates"][0]["availability"]["earliest"] == "2026-11-30T08:00:00+01:00"
    assert names(berlin_clean) == ["CleanCrew Berlin"]
    assert names(vienna_clean) == ["Sauber & Co Wien"]


async def test_time_off_or_closed_ranks_below_open(app_client):
    _, services = app_client
    async with services.db.tx() as tx:
        field_ops = await vendor_id(tx, "Arbio Field Ops Berlin")
        open_all_week = await add_handyman(tx, "Kiez Handwerk", [1, 2, 3, 4, 5, 6, 7])
        weekdays_only = await add_handyman(tx, "Werktags Service", [1, 2, 3, 4, 5])
        before = await match(tx, services, "handyman", ["lock_batteries"], STUDIO_11)
        # Field Ops is off for the whole window.
        await tx.insert(
            vendor_time_off,
            {
                "vendor_id": field_ops,
                "period": Range(
                    SAT_10 - timedelta(hours=1), SAT_20 + timedelta(hours=1), bounds="[)"
                ),
                "reason": "car broke down",
                "set_by": "test",
            },
        )
        after = await match(tx, services, "handyman", ["lock_batteries"], STUDIO_11)
    by_name = {c["name"]: c for c in before["candidates"]}
    assert names(before)[0] == "Arbio Field Ops Berlin"
    assert names(before).index("Kiez Handwerk") < names(before).index("Werktags Service")
    assert by_name["Werktags Service"]["availability"]["mode"] == "later"
    assert by_name["Kiez Handwerk"]["vendor_id"] == open_all_week
    assert by_name["Werktags Service"]["vendor_id"] == weekdays_only

    order = names(after)
    assert order[0] == "Kiez Handwerk"
    assert order.index("Arbio Field Ops Berlin") > order.index("Kiez Handwerk")
    off = next(c for c in after["candidates"] if c["name"] == "Arbio Field Ops Berlin")
    assert off["availability"]["mode"] == "later"
    assert off["availability"]["time_off"] is True
    assert any("time off" in r for r in off["reasons"])


async def test_a_declined_vendor_never_comes_back(app_client):
    _, services = app_client
    async with services.db.tx() as tx:
        field_ops = await vendor_id(tx, "Arbio Field Ops Berlin")
        kiez = await add_handyman(tx, "Kiez Handwerk", [1, 2, 3, 4, 5, 6, 7])
        result = await match(
            tx, services, "handyman", ["lock_batteries"], STUDIO_11, exclude_vendor_ids=[field_ops]
        )
        both = await match(
            tx,
            services,
            "handyman",
            ["lock_batteries"],
            STUDIO_11,
            exclude_vendor_ids=[field_ops, kiez],
        )
    assert "Arbio Field Ops Berlin" not in names(result)
    assert names(result) == ["Kiez Handwerk"]
    assert both["candidates"] == []
    assert "declined" in both["gaps"][0]["detail"]


async def test_preferences_move_the_ranking(app_client):
    _, services = app_client
    async with services.db.tx() as tx:
        await add_handyman(tx, "Kiez Handwerk", [1, 2, 3, 4, 5, 6, 7])
        field_ops = await vendor_id(tx, "Arbio Field Ops Berlin")
        await store.set_preference(
            tx,
            {
                "scope_type": "unit",
                "scope_id": STUDIO_11,
                "trade": "handyman",
                "vendor_id": field_ops,
                "kind": "avoid",
                "reason": "lost the spare key here",
            },
            by="test",
        )
        result = await match(tx, services, "handyman", ["lock_batteries"], STUDIO_11)
    assert names(result)[0] == "Kiez Handwerk"
    avoided = next(c for c in result["candidates"] if c["vendor_id"] == field_ops)
    assert avoided["preference"] == "avoid"
    assert any("avoid" in r for r in avoided["reasons"])


async def test_missing_skill_ranks_lower_and_is_reported(app_client):
    _, services = app_client
    async with services.db.tx() as tx:
        result = await match(tx, services, "handyman", ["window_glazing"], STUDIO_11)
    assert names(result) == ["Arbio Field Ops Berlin"]  # a skill filters nothing
    assert result["gaps"][0]["skills"] == ["window_glazing"]


async def test_free_in_window(app_client):
    _, services = app_client
    now = services.now()
    async with services.db.tx() as tx:
        kowalczyk = await vendor_id(tx, "Haustechnik Kowalczyk")
        elektro = await vendor_id(tx, "ElektroBlitz Berlin")
        pest = await vendor_id(tx, "Schädlingsfrei Wien")
        wagner = await vendor_id(tx, "Installateur Wagner")
        k = await free_in_window(tx, kowalczyk, SAT_10, SAT_20)
        e = await free_in_window(tx, elektro, SAT_10, SAT_20)
        p = await free_in_window(tx, pest, SAT_10, SAT_20, trade="pest_control", now=now)
        w = await free_in_window(tx, wagner, SAT_10, SAT_20)
        w_after = await free_in_window(tx, wagner, SAT_10 + timedelta(hours=3), SAT_20)
    assert k["mode"] == "emergency" and float(k["callout_eur"]) == 180
    assert k["next_regular"] == datetime.fromisoformat("2026-11-30T07:00:00+01:00")
    assert e["mode"] == "later"
    assert e["earliest"] == datetime.fromisoformat("2026-11-30T08:00:00+01:00")
    assert p["mode"] == "later" and p["lead_time_days"] == 2
    assert p["earliest"] == datetime.fromisoformat("2026-11-30T08:00:00+01:00")
    assert w["mode"] == "regular"
    assert w["until"] == datetime.fromisoformat("2026-11-28T12:00:00+01:00")
    assert w_after["mode"] == "later"
    assert w_after["earliest"] == datetime.fromisoformat("2026-11-30T07:30:00+01:00")


async def test_worker_days_count(app_client):
    _, services = app_client
    wed_from = datetime.fromisoformat("2026-12-02T09:00:00+01:00")
    wed_to = datetime.fromisoformat("2026-12-02T19:00:00+01:00")
    async with services.db.tx() as tx:
        clean = await vendor_id(tx, "CleanCrew Berlin")
        sat = await free_in_window(tx, clean, SAT_10, SAT_20)
        # Neither Olena (not Wednesdays) nor Ana (Thursday to Monday) works on Wednesday.
        wed = await free_in_window(tx, clean, wed_from, wed_to)
    assert sat["mode"] == "regular"
    assert wed["mode"] == "later"
    assert wed["earliest"] == datetime.fromisoformat("2026-12-03T10:00:00+01:00")


async def test_coverage_on_the_pack(app_client):
    _, services = app_client
    async with services.db.tx() as tx:
        rows = await coverage(tx, services, SAT_10, SAT_10 + timedelta(hours=72))
    cov = {(r["trade"], r["city"]): r for r in rows}
    assert len(rows) == 9 * 2
    assert cov[("locksmith", "Berlin")]["status"] == "none"
    assert cov[("locksmith", "Wien")]["status"] == "none"
    for trade in ("electrical", "appliance"):
        row = cov[(trade, "Berlin")]
        assert row["status"] == "regular" and row["regular_now"] is False
        assert row["regular_from"].isoformat() == "2026-11-30T08:00:00+01:00"
        assert "No regular cover until Mon 30 Nov 08:00" in row["detail"]
    assert cov[("electrical", "Wien")]["status"] == "none"
    assert cov[("pest_control", "Berlin")]["status"] == "none"
    assert cov[("pest_control", "Wien")]["regular_from"].isoformat().startswith("2026-11-30")
    painting = cov[("painting", "Berlin")]
    assert painting["status"] == "none"
    assert "Malermeister Kunz is incomplete (no contact details)" in painting["detail"]
    for trade in ("heating", "plumbing"):
        row = cov[(trade, "Berlin")]
        assert row["regular_now"] is False
        assert row["emergency_from"].isoformat() == "2026-11-28T10:00:00+01:00"
        assert "only at the emergency rate" in row["detail"]
        assert "180 EUR call-out" in row["detail"]
        assert "No regular cover until Mon 30 Nov 07:00" in row["detail"]
        vienna = cov[(trade, "Wien")]
        assert vienna["regular_now"] is True
        assert "No regular cover from Sat 28 Nov 12:00 until Mon 30 Nov 07:30" in vienna["detail"]
    assert cov[("handyman", "Berlin")]["regular_now"] is True
    assert cov[("handyman", "Wien")]["regular_now"] is False
    assert cov[("cleaning", "Berlin")]["status"] == "regular"


async def test_stats_from_ticket_history(app_client):
    _, services = app_client
    async with services.db.tx() as tx:
        k = await stats(tx, await vendor_id(tx, "Haustechnik Kowalczyk"))
        c = await stats(tx, await vendor_id(tx, "CleanCrew Berlin"))
    assert k["jobs_done"] == 1
    assert k["last_job_at"].date().isoformat() == "2026-11-12"
    assert k["declined"] == 0 and k["unanswered"] == 0
    assert c["jobs_done"] == 33
    assert c["open_jobs"] == 20
