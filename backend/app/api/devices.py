"""Unified device/sensor inspection, sensor telemetry updates, and stay lifecycle triggers."""

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends
from pydantic import AwareDatetime, BaseModel

from app.adapters import sensors as sensor_adapter
from app.api.deps import ApiError, get_services, jsonable
from app.db.models import reservations, units
from app.devices.sweep import sweep_unit_devices
from app.identity.claims import ADMIN_OR_SERVICE, Claims
from app.scheduler.handlers.base import LIVE
from app.services import Services
from app.stays.lifecycle import evaluate_stay, record_stay_time_change

router = APIRouter(tags=["devices"])

Svc = Annotated[Services, Depends(get_services)]
Staff = Annotated[Claims, Depends(ADMIN_OR_SERVICE)]


class SensorPatch(BaseModel):
    status: Literal["online", "offline", "alert", "tampered"] | None = None
    battery: int | None = None
    reading: dict[str, Any] | None = None
    evaluate_lifecycle: bool = False


class StayLifecycleIn(BaseModel):
    approved_checkin_at: AwareDatetime | None = None
    approved_checkout_at: AwareDatetime | None = None
    actual_checkin_at: AwareDatetime | None = None
    actual_checkout_at: AwareDatetime | None = None
    reason: str = ""


@router.get("/units/{unit_id}/devices")
async def get_unit_devices_api(
    unit_id: str,
    services: Svc,
    _: Staff,
    phase: Literal["pre_arrival", "post_departure", "inspect"] = "inspect",
    reservation_id: str | None = None,
) -> dict[str, Any]:
    """Live unified status across smart locks, climate devices, and apartment sensors."""
    async with services.db.tx() as tx:
        if await tx.get(units, unit_id) is None:
            raise ApiError(404, "not_found", f"No unit {unit_id}")
        rsv = await tx.get(reservations, reservation_id) if reservation_id else None
        out = await sweep_unit_devices(
            tx, unit_id, phase=phase, reservation=rsv, now=services.now()
        )
    return jsonable(out)


@router.patch("/sensors/{sensor_id}")
async def patch_sensor_api(
    sensor_id: str,
    body: SensorPatch,
    services: Svc,
    _: Staff,
) -> dict[str, Any]:
    """Update a sensor's reading/status/battery (for IoT webhooks or live demos)."""
    now = services.now()
    async with services.db.tx() as tx:
        row = await sensor_adapter.update_sensor(
            tx,
            sensor_id,
            now=now,
            status=body.status,
            battery=body.battery,
            reading=body.reading,
        )
        if row is None:
            raise ApiError(404, "not_found", f"No sensor {sensor_id}")
        lifecycle_runs: list[dict[str, Any]] = []
        if body.evaluate_lifecycle:
            stays = await tx.all(
                tx.select(
                    reservations,
                    reservations.c.unit_id == row["unit_id"],
                    reservations.c.lifecycle_state.in_((*LIVE, "completed")),
                ).order_by(reservations.c.arrival_date)
            )
            for stay in stays:
                lifecycle_runs.append(await evaluate_stay(tx, services, stay))
    return jsonable({"sensor": sensor_adapter.describe(row), "lifecycle": lifecycle_runs})


@router.post("/stays/{reservation_id}/lifecycle")
async def update_stay_lifecycle_api(
    reservation_id: str,
    body: StayLifecycleIn,
    services: Svc,
    _: Staff,
) -> dict[str, Any]:
    """Record early check-in, late check-out, or actual arrival/departure and run triggers immediately."""
    async with services.db.tx() as tx:
        try:
            out = await record_stay_time_change(
                tx,
                services,
                reservation_id,
                approved_checkin_at=body.approved_checkin_at,
                approved_checkout_at=body.approved_checkout_at,
                actual_checkin_at=body.actual_checkin_at,
                actual_checkout_at=body.actual_checkout_at,
                reason=body.reason,
            )
        except ValueError as exc:
            raise ApiError(404, "not_found", str(exc)) from exc
    return jsonable(out)


__all__ = ["router"]
