"""Weather and climate tools for getting a flat ready before a guest arrives.

``get_weather`` and ``get_climate`` are reads. ``set_climate`` is a change and goes through
the gate: a hard rule keeps the agent off the thermostat of a flat where another guest
is staying (section 11). Setting a device is undoable; the undo restores the old program.
"""

from datetime import date, datetime, timedelta
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.adapters import climate as adapter
from app.db.models import faults, needs, reservations, units
from app.db.session import Row, Tx
from app.gate.hard_rules import LIVE, _building_runs_heating, stay_live_at
from app.integrations import weather
from app.scheduler.handlers.base import arrival_at, departure_at, local_date
from app.tools.registry import ToolCtx, ToolError, registry

HEATING_FAMILIES = ("heating", "hot_water", "boiler", "building_heating")


def _iso(v: Any) -> Any:
    return v.isoformat() if isinstance(v, datetime | date) else v


async def _stay(ctx: ToolCtx, tx: Tx, reservation_id: str | None) -> Row | None:
    rid = reservation_id or ctx.reservation_id
    if not rid:
        return None
    if ctx.reservation_id and rid != ctx.reservation_id:
        raise ToolError("Only this case's own stay can be read")
    return await tx.get(reservations, rid)


async def _next_stay(tx: Tx, unit_id: str, now: datetime) -> Row | None:
    rows = await tx.all(
        tx.select(
            reservations,
            reservations.c.unit_id == unit_id,
            reservations.c.lifecycle_state.in_(LIVE),
            reservations.c.departure_date >= local_date(now),
        ).order_by(reservations.c.arrival_date)
    )
    return next((r for r in rows if departure_at(r) > now), None)


async def _record_reading(ctx: ToolCtx, tx: Tx) -> None:
    """A thermostat that confirms the flat will be warm is the proof the need asks for."""
    if ctx.need is None:
        return
    need = await tx.get(needs, ctx.need["id"])
    if need is None or need["status"] != "open":
        return
    seen = list(need["proof_seen"] or [])
    if "device_reading" not in seen:
        await tx.set(needs, need["id"], proof_seen=[*seen, "device_reading"])


# --------------------------------------------------------------------------- get_weather


class GetWeather(BaseModel):
    reservation_id: str | None = Field(None, description="Defaults to this case's stay")
    unit_id: str | None = Field(None, description="Use instead of a stay to read a flat's city")
    nights: int = Field(2, ge=1, le=7, description="How many nights from arrival to look at")


@registry.register(
    "get_weather",
    GetWeather,
    description=(
        "Daily forecast for the flat's city over the stay's first nights (or from today, if the "
        "guest is already in), with signals: cold, frost, ice, snow, heat, storm, heavy_rain."
    ),
    group="reads",
)
async def get_weather(ctx: ToolCtx, tx: Tx, args: GetWeather) -> dict[str, Any]:
    now = ctx.now()
    stay = await _stay(ctx, tx, args.reservation_id)
    unit_id = (
        args.unit_id
        or (stay["unit_id"] if stay else None)
        or (ctx.case["unit_id"] if ctx.case else None)
    )
    unit = await tx.get(units, unit_id) if unit_id else None
    if unit is None:
        raise ToolError("No flat to read the weather for")
    first = max(stay["arrival_date"], local_date(now)) if stay else local_date(now)
    last = first + timedelta(days=args.nights)
    if stay:
        last = min(last, stay["departure_date"])
    days = await weather.forecast(ctx.services, unit["city"] or "", first, last)
    out = {
        "city": unit["city"],
        "source": weather.mode(ctx.services),
        "from": first.isoformat(),
        "to": last.isoformat(),
        "days": days,
        **weather.assess(days),
    }
    if stay:
        out["arrival_at"] = arrival_at(stay).isoformat()
        out["guest_in_flat"] = arrival_at(stay) <= now < departure_at(stay)
    return out


# --------------------------------------------------------------------------- get_climate


class GetClimate(BaseModel):
    unit_id: str | None = Field(None, description="Defaults to this case's flat")
    target_c: float = Field(adapter.COMFORT_C, ge=16, le=23)


@registry.register(
    "get_climate",
    GetClimate,
    description=(
        "The flat's heating: how it is heated, its smart thermostats (mode, setpoint, "
        "temperature now, how fast it warms), open heating faults, who is in the flat, and "
        "when heating must start so the flat is at target_c by the next check-in."
    ),
    group="reads",
)
async def get_climate(ctx: ToolCtx, tx: Tx, args: GetClimate) -> dict[str, Any]:
    now = ctx.now()
    uid = args.unit_id or (ctx.case["unit_id"] if ctx.case else None)
    unit = await tx.get(units, uid) if uid else None
    if unit is None:
        raise ToolError("No flat given")
    tech = (unit["raw"].get("profile") or {}).get("technical") or {}
    devices = await adapter.for_unit(tx, unit["resource_id"], now)
    in_flat = await stay_live_at(tx, unit["resource_id"], now)
    stay = await _stay(ctx, tx, None) if ctx.reservation_id else None
    stay = stay or await _next_stay(tx, unit["resource_id"], now)
    arrives = arrival_at(stay) if stay else None
    other_guest = (
        in_flat if in_flat and (not stay or in_flat["resource_id"] != stay["resource_id"]) else None
    )
    free_from = departure_at(other_guest) if other_guest else None
    scope = [s for s in (unit["resource_id"], unit["building_id"], unit["property_id"]) if s]
    open_faults = await tx.all(
        tx.select(
            faults,
            faults.c.status == "open",
            faults.c.scope_id.in_(scope),
            faults.c.family.in_(HEATING_FAMILIES),
        )
    )
    out_devices = []
    ready = False
    for d in devices:
        item = adapter.describe(d, now)
        if arrives and d["status"] == "online" and "heat" in (d["capabilities"] or []):
            temp = adapter.temperature_at(d, now)
            heating_to = (
                d["setpoint_c"] if d["mode"] == "heat" else (d["scheduled"] or {}).get("setpoint_c")
            )
            if heating_to is not None and heating_to >= args.target_c - 1:
                start = now
                if d["scheduled"] and d["mode"] != "heat":
                    start = datetime.fromisoformat(d["scheduled"]["start_at"])
                    temp = adapter.temperature_at(d, start)
                item["ready_at"] = adapter.ready_at(
                    {
                        **dict(d),
                        "mode": "heat",
                        "setpoint_c": heating_to,
                        "current_c": temp,
                        "changed_at": start,
                    },
                    args.target_c - 1,
                    start,
                ).isoformat()
                ready = ready or datetime.fromisoformat(item["ready_at"]) <= arrives
            # Start early enough for check-in, but not before the guest in the flat leaves.
            hours = max(args.target_c - (temp or args.target_c), 0) / (d["rate_c_per_h"] or 1.5)
            item["heat_from"] = max(
                arrives - timedelta(hours=hours + 0.5), free_from or arrives - timedelta(days=1)
            ).isoformat()
        out_devices.append(item)
    if ready:
        await _record_reading(ctx, tx)
    return {
        "unit_id": unit["resource_id"],
        "unit_name": unit["name"],
        "heating": tech.get("heating"),
        "building_runs_heating": await _building_runs_heating(tx, unit["resource_id"]),
        "devices": out_devices,
        "ready_for_arrival": ready,
        "open_heating_faults": [
            {"fault_id": f["id"], "symptom": f["symptom"], "owner_party": f["owner_party"]}
            for f in open_faults
        ],
        "guest_in_flat": in_flat["resource_id"] if in_flat else None,
        # Another guest's stay: their climate is theirs until they leave (hard rule 10).
        "flat_free_from": _iso(free_from),
        "next_reservation_id": stay["resource_id"] if stay else None,
        "next_arrival_at": _iso(arrives),
    }


# --------------------------------------------------------------------------- set_climate


class SetClimate(BaseModel):
    unit_id: str | None = Field(None, description="Defaults to this case's flat")
    device_id: str | None = Field(None, description="Defaults to the flat's only device")
    mode: Literal["heat", "cool", "eco", "off"]
    setpoint_c: float | None = Field(None, description="Heat 16–23, cool 22–27, eco 12–18")
    start_at: datetime | None = Field(None, description="Start later; omit to start now")
    reason: str = Field(..., min_length=3)


async def _permission(ctx: ToolCtx, tx: Tx, args: SetClimate) -> tuple[dict, dict]:
    uid = args.unit_id or (ctx.case["unit_id"] if ctx.case else None)
    unit = await tx.get(units, uid) if uid else None
    resource = {"type": "unit", "id": uid, "city": unit["city"] if unit else None}
    return resource, {"mode": args.mode, "setpoint_c": args.setpoint_c}


@registry.register(
    "set_climate",
    SetClimate,
    description=(
        "Set a flat's smart thermostat or AC: heat, cool, eco or off, now or from start_at. "
        "Use it to warm an empty flat before check-in. Not while another guest is in the flat."
    ),
    group="resources",
    permission=_permission,
)
async def set_climate(ctx: ToolCtx, tx: Tx, args: SetClimate) -> dict[str, Any]:
    now = ctx.now()
    uid = args.unit_id or (ctx.case["unit_id"] if ctx.case else None)
    if not uid:
        raise ToolError("No flat given")
    devices = await adapter.for_unit(tx, uid, now)
    if args.device_id:
        devices = [d for d in devices if d["resource_id"] == args.device_id]
    if not devices:
        raise ToolError("This flat has no smart thermostat; open a warm-up check for the team")
    device = devices[0]
    if device["status"] != "online":
        raise ToolError(f"{device['name']} is {device['status']}")
    if args.mode not in (device["capabilities"] or []):
        raise ToolError(f"{device['name']} cannot {args.mode}")
    setpoint = args.setpoint_c
    if args.mode in adapter.RANGES:
        lo, hi = adapter.RANGES[args.mode]
        if setpoint is None:
            setpoint = {"heat": adapter.COMFORT_C, "cool": adapter.COOL_C, "eco": 17.0}[args.mode]
        if not lo <= setpoint <= hi:
            raise ToolError(f"{args.mode} setpoint must be between {lo:.0f} and {hi:.0f} °C")
    else:
        setpoint = None
    start = args.start_at if args.start_at and args.start_at > now else None
    by = f"agent:session:{ctx.session_id}"
    row, previous = await adapter.apply(
        tx,
        device,
        mode=args.mode,
        setpoint_c=setpoint,
        start_at=start,
        now=now,
        by=by,
        reason=args.reason,
    )
    out: dict[str, Any] = {
        "device": adapter.describe(row, now),
        "starts_at": _iso(start or now),
        "_undo": {"restore_climate": [previous]},
    }
    if args.mode in ("heat", "cool") and setpoint is not None:
        program = {**dict(row), "mode": args.mode, "setpoint_c": setpoint}
        begin = start or now
        program["current_c"] = adapter.temperature_at(row, begin)
        program["changed_at"] = begin
        out["ready_at"] = adapter.ready_at(program, setpoint - 1, begin).isoformat()
    if args.mode == "heat":
        await _record_reading(ctx, tx)
    return out
