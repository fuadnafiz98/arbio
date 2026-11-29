"""``weather_watch``: the forecast for every arrival in the next 36 hours.

For each stay that has not started yet, it reads the forecast for the flat's city over
the first nights and, when the weather calls for something (a cold night, snow, ice, a
storm, heat), writes a finding and wakes the stay's case. The check never acts: the
agent reads the flat's heating and decides whether to warm it, send a tip, ask the
team to check the flat, or do nothing (playbook ``weather_prep``).

A finding is deduplicated per stay and set of signals, so a re-run with the same
forecast adds nothing, and a forecast that turns colder wakes the case again.
"""

from datetime import timedelta
from typing import Any

from app.adapters import climate as climate_adapter
from app.db.models import reservations
from app.integrations import weather
from app.scheduler.handlers.base import (
    LIVE,
    add_finding,
    arrival_at,
    emit_finding,
    iso,
    local_date,
    result,
    unit_rows,
)

HORIZON = timedelta(hours=36)
NIGHTS = 2
# Signals worth waking the agent for. Rain alone is not.
ACTIONABLE = {"cold", "ice", "snow", "heat", "storm", "heavy_rain"}


async def run(services: Any, task: Any) -> dict[str, Any]:
    now = services.now()
    events = found = 0
    async with services.db.tx() as tx:
        units = await unit_rows(tx)
        stays = await tx.all(
            tx.select(
                reservations,
                reservations.c.lifecycle_state.in_(LIVE),
                reservations.c.arrival_date >= local_date(now),
                reservations.c.arrival_date <= local_date(now + HORIZON),
            ).order_by(reservations.c.arrival_date, reservations.c.resource_id)
        )
        forecasts: dict[tuple[str, Any, Any], list[dict[str, Any]]] = {}
        for stay in stays:
            arrives = arrival_at(stay)
            if not now < arrives <= now + HORIZON:
                continue
            unit = units.get(stay["unit_id"])
            if unit is None or not unit["city"]:
                continue
            first = stay["arrival_date"]
            last = min(first + timedelta(days=NIGHTS), stay["departure_date"])
            key = (unit["city"], first, last)
            if key not in forecasts:
                forecasts[key] = await weather.forecast(services, unit["city"], first, last)
            days = forecasts[key]
            seen = weather.assess(days)
            signals = [s for s in seen["signals"] if s in ACTIONABLE or s == "frost"]
            if not ACTIONABLE & set(signals):
                continue
            devices = await climate_adapter.for_unit(tx, unit["resource_id"], now)
            device_note = (
                ", ".join(
                    f"{d['name']} {d['mode']}"
                    + (f" {d['setpoint_c']:.0f} °C" if d["setpoint_c"] is not None else "")
                    for d in devices
                )
                or "no smart thermostat"
            )
            summary = (
                f"{stay['guest_name'] or 'Guest'} arrives in {unit['name']} "
                f"{arrives:%a %d %b %H:%M}: {seen['summary']} ({', '.join(signals)}); {device_note}"
            )
            cold_soon = "cold" in signals and arrives - now < timedelta(hours=12)
            finding = await add_finding(
                tx,
                services,
                task,
                check="weather_watch",
                dedupe_key=f"weather_watch:{stay['resource_id']}:{'+'.join(sorted(signals))}",
                summary=summary,
                situation_type="weather_prep",
                subject_ref=stay["resource_id"],
                proof=[stay["resource_id"], f"forecast:{unit['city']}:{first.isoformat()}"],
                affected_stays=[stay["resource_id"]],
                deadline_at=arrives,
                city=unit["city"],
                property_id=unit["property_id"],
                severity=70 if cold_soon else 55,
            )
            if finding is None:
                continue
            found += 1
            refs = {
                "reservation_id": stay["resource_id"],
                "unit_id": unit["resource_id"],
                "city": unit["city"],
                "arrival_at": iso(arrives),
                "signals": signals,
                "forecast": seen,
                "days": days,
                "devices": [d["resource_id"] for d in devices],
                "situation_type": "weather_prep",
            }
            events += await emit_finding(tx, services, finding, refs)
    return result(events, found)
