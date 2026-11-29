"""Unified device & sensor inspection read tool for the agent and declarative triggers."""

from typing import Any, Literal

from pydantic import BaseModel, Field

from app.db.models import reservations
from app.db.session import Tx
from app.devices.sweep import sweep_unit_devices
from app.tools.registry import ToolCtx, ToolError, registry


class GetUnitDevices(BaseModel):
    unit_id: str | None = Field(None, description="Defaults to this case's or fault's flat")
    reservation_id: str | None = Field(None, description="Defaults to this case's stay")
    phase: Literal["pre_arrival", "post_departure", "inspect"] = Field(
        "inspect",
        description="Context for the check: pre_arrival, post_departure, or inspect",
    )


@registry.register(
    "get_unit_devices",
    GetUnitDevices,
    description=(
        "Inspect all devices and sensors in a flat (smart locks, climate thermostats, smoke "
        "detectors, leak/humidity sensors, Wi-Fi router, window contacts, occupancy) and list "
        "any issues with ontology-resolved owners and recommended actions."
    ),
    group="reads",
)
async def get_unit_devices(ctx: ToolCtx, tx: Tx, args: GetUnitDevices) -> dict[str, Any]:
    rid = args.reservation_id or ctx.reservation_id
    rsv = await tx.get(reservations, rid) if rid else None
    uid = (
        args.unit_id
        or (rsv["unit_id"] if rsv else None)
        or (ctx.case["unit_id"] if ctx.case else None)
        or (ctx.fault["scope_id"] if ctx.fault and ctx.fault["scope"] == "unit" else None)
    )
    if not uid:
        raise ToolError("No flat given to inspect devices for")
    return await sweep_unit_devices(tx, uid, phase=args.phase, reservation=rsv, now=ctx.now())
