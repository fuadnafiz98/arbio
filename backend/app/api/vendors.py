"""Vendor directory (role ``admin``): the data the agent chooses from.

Changes ask the permission port: ``vendor:edit`` for records, preferences and trades,
``vendor:approve`` to make a ``candidate`` or ``incomplete`` vendor active. Pausing a
vendor hands its open offers back to the agent.
"""

import re
from datetime import date, time, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from app.api.deps import ApiError, get_services, jsonable, page, require_permission
from app.db.models import units, vendors
from app.identity.claims import ADMIN, Claims
from app.identity.scope import not_found
from app.planning.service import calendar_change, lock_calendar
from app.services import Services
from app.vendors import store
from app.vendors.coverage import coverage
from app.vendors.match import UnknownUnit, find_vendors

router = APIRouter(tags=["vendors"])

Svc = Annotated[Services, Depends(get_services)]
Who = Annotated[Claims, Depends(ADMIN)]

SLUG = re.compile(r"^[a-z][a-z0-9_]{1,40}$")


# --------------------------------------------------------------------------- bodies


class ServiceIn(BaseModel):
    trade: str
    skills: list[str] = []
    lead_time_days: int = Field(default=0, ge=0, le=60)
    notes: str | None = None


class AreaIn(BaseModel):
    city: str = Field(min_length=1)
    postcodes: list[str] | None = None


class HoursIn(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    weekday: int | None = Field(default=None, ge=1, le=7)
    weekdays: list[Annotated[int, Field(ge=1, le=7)]] | None = None
    from_: time = Field(alias="from")
    to: time
    mode: Literal["regular", "emergency"] = "regular"
    callout_eur: float | None = Field(default=None, ge=0)
    price_note: str | None = None
    valid_on: dict[Literal["from", "to"], date] | None = None

    @model_validator(mode="after")
    def _days(self) -> "HoursIn":
        if self.weekday is None and not self.weekdays:
            raise ValueError("give weekday or weekdays")
        return self


class WorkerIn(BaseModel):
    id: int | None = None
    name: str = Field(min_length=1)
    languages: list[str] = []
    weekdays: list[Annotated[int, Field(ge=1, le=7)]] | None = None
    status: Literal["active", "inactive"] = "active"
    skills: list[str] = []
    base_lat: float | None = Field(default=None, ge=-90, le=90)
    base_lon: float | None = Field(default=None, ge=-180, le=180)


class VendorIn(BaseModel):
    name: str = Field(min_length=1)
    legal_name: str | None = None
    internal: bool = False
    languages: list[str] = []
    contacts: list[dict[str, Any]] = []
    base_city: str | None = None
    base_lat: float | None = None
    base_lon: float | None = None
    max_parallel_jobs: int = Field(default=2, ge=1, le=50)
    hours_text: str | None = None
    notes: str | None = None
    services: list[ServiceIn] = []
    areas: list[AreaIn] = []
    hours: list[HoursIn] = []
    workers: list[WorkerIn] = []


class VendorPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1)
    legal_name: str | None = None
    internal: bool | None = None
    languages: list[str] | None = None
    contacts: list[dict[str, Any]] | None = None
    base_city: str | None = None
    base_lat: float | None = None
    base_lon: float | None = None
    max_parallel_jobs: int | None = Field(default=None, ge=1, le=50)
    hours_text: str | None = None
    notes: str | None = None
    services: list[ServiceIn] | None = None
    areas: list[AreaIn] | None = None
    hours: list[HoursIn] | None = None
    workers: list[WorkerIn] | None = None


class StatusIn(BaseModel):
    status: Literal["active", "paused"]
    reason: str | None = None


class PreferenceIn(BaseModel):
    scope_type: Literal["city", "property", "building", "unit"]
    scope_id: str = Field(min_length=1)
    trade: str
    vendor_id: int
    kind: Literal["preferred", "avoid"]
    reason: str | None = None


class TradeIn(BaseModel):
    slug: str
    title: str = Field(min_length=1)


# --------------------------------------------------------------------------- helpers


def _store_error(exc: store.StoreError) -> ApiError:
    return ApiError(exc.status, exc.code, str(exc), exc.details)


def _dump(model: BaseModel, *, partial: bool = False) -> dict[str, Any]:
    data = model.model_dump(by_alias=True, exclude_unset=partial)
    for key in ("services", "areas", "hours", "workers"):
        if key in data and data[key] is None and partial:
            data.pop(key)
    return data


async def _check_trades(tx: Any, data: dict[str, Any]) -> None:
    slugs = [s["trade"] for s in data.get("services") or []]
    unknown = await store.unknown_trades(tx, slugs)
    if unknown:
        raise ApiError(422, "unknown_trade", "Unknown trade", {"trades": unknown})


async def _record(tx: Any, services: Services, vendor_id: int) -> dict[str, Any]:
    rec = await store.record(tx, vendor_id, services.now())
    if rec is None:
        raise not_found("vendor")
    return jsonable(rec)


# --------------------------------------------------------------------------- directory


@router.get("/vendors")
async def vendor_list(
    claims: Who,
    services: Svc,
    trade: str | None = None,
    city: str | None = None,
    status: str | None = None,
    internal: bool | None = None,
    q: str | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: str | None = None,
) -> dict[str, Any]:
    async with services.db.tx() as tx:
        items = await store.list_vendors(
            tx, trade=trade, city=city, status=status, internal=internal, q=q
        )
    return jsonable(page(items, limit, cursor))


@router.get("/vendors/match")
async def vendor_match(
    claims: Who,
    services: Svc,
    trade: str,
    unit_id: str,
    skills: str | None = None,
    from_: Annotated[AwareDatetime | None, Query(alias="from")] = None,
    to: AwareDatetime | None = None,
    exclude_vendor_ids: str | None = None,
) -> dict[str, Any]:
    start = from_ or services.now()
    end = to or start + timedelta(hours=24)
    if end <= start:
        raise ApiError(400, "bad_window", "'to' must be after 'from'")
    excluded = [int(x) for x in (exclude_vendor_ids or "").split(",") if x.strip().isdigit()]
    async with services.db.tx() as tx:
        try:
            result = await find_vendors(
                tx,
                services,
                trade=trade,
                skills=[s.strip() for s in (skills or "").split(",") if s.strip()],
                unit_id=unit_id,
                window_from=start,
                window_to=end,
                exclude_vendor_ids=excluded,
            )
        except UnknownUnit as exc:
            raise not_found("unit") from exc
    return {"window": jsonable({"from": start, "to": end}), **result}


@router.get("/vendors/coverage")
async def vendor_coverage(
    claims: Who,
    services: Svc,
    from_: Annotated[AwareDatetime | None, Query(alias="from")] = None,
    to: AwareDatetime | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: str | None = None,
) -> dict[str, Any]:
    start = from_ or services.now()
    end = to or start + timedelta(hours=72)
    if end <= start:
        raise ApiError(400, "bad_window", "'to' must be after 'from'")
    async with services.db.tx() as tx:
        rows = await coverage(tx, services, start, end)
    return jsonable({"from": start, "to": end, **page(rows, limit, cursor)})


@router.get("/vendors/{vendor_id}")
async def vendor_get(vendor_id: int, claims: Who, services: Svc) -> dict[str, Any]:
    async with services.db.tx() as tx:
        return await _record(tx, services, vendor_id)


@router.post("/vendors", status_code=201)
async def vendor_create(body: VendorIn, claims: Who, services: Svc) -> dict[str, Any]:
    await require_permission(services, claims, "vendor:edit", {"vendor_id": None})
    data = _dump(body)
    async with services.db.tx() as tx:
        await _check_trades(tx, data)
        row = await store.create_vendor(tx, data, source="admin")
        return await _record(tx, services, row["id"])


@router.patch("/vendors/{vendor_id}")
async def vendor_patch(
    vendor_id: int, body: VendorPatch, claims: Who, services: Svc
) -> dict[str, Any]:
    await require_permission(services, claims, "vendor:edit", {"vendor_id": vendor_id})
    data = _dump(body, partial=True)
    async with services.db.tx() as tx:
        await lock_calendar(tx)
        if await tx.get(vendors, vendor_id) is None:
            raise not_found("vendor")
        await _check_trades(tx, data)
        try:
            await store.update_vendor(tx, vendor_id, data)
        except store.StoreError as exc:
            raise _store_error(exc) from exc
        await calendar_change(
            tx,
            services,
            vendor_id,
            "vendor_record_changed",
            key=f"vendor-record:{vendor_id}:{services.now().isoformat()}",
        )
        return await _record(tx, services, vendor_id)


@router.post("/vendors/{vendor_id}/status")
async def vendor_status(
    vendor_id: int, body: StatusIn, claims: Who, services: Svc
) -> dict[str, Any]:
    async with services.db.tx() as tx:
        await lock_calendar(tx)
        v = await tx.get(vendors, vendor_id)
        if v is None:
            raise not_found("vendor")
        approving = body.status == "active" and v["status"] in ("candidate", "incomplete")
        await require_permission(
            services,
            claims,
            "vendor:approve" if approving else "vendor:edit",
            {"vendor_id": vendor_id, "from_status": v["status"], "to_status": body.status},
        )
        try:
            _, handed = await store.set_status(
                tx, services, vendor_id, body.status, by=claims.sub, reason=body.reason
            )
        except store.StoreError as exc:
            raise _store_error(exc) from exc
        await calendar_change(
            tx,
            services,
            vendor_id,
            "vendor_status_changed",
            key=f"vendor-status:{vendor_id}:{body.status}:{services.now().isoformat()}",
        )
        rec = await _record(tx, services, vendor_id)
    return {**rec, "handed_back": handed}


@router.put("/vendor-preferences")
async def vendor_preference(body: PreferenceIn, claims: Who, services: Svc) -> dict[str, Any]:
    await require_permission(
        services, claims, "vendor:edit", {"vendor_id": body.vendor_id, "trade": body.trade}
    )
    async with services.db.tx() as tx:
        if await tx.get(vendors, body.vendor_id) is None:
            raise not_found("vendor")
        if await store.unknown_trades(tx, [body.trade]):
            raise ApiError(422, "unknown_trade", "Unknown trade", {"trades": [body.trade]})
        if body.scope_type == "unit" and await tx.get(units, body.scope_id) is None:
            raise not_found("unit")
        row = await store.set_preference(tx, body.model_dump(), by=claims.sub)
    return jsonable(store.preference_out(row))


@router.get("/trades")
async def trade_list(
    claims: Who,
    services: Svc,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: str | None = None,
) -> dict[str, Any]:
    async with services.db.tx() as tx:
        rows = await store.list_trades(tx)
    items = [{"slug": r["slug"], "title": r["title"]} for r in rows]
    return page(items, limit, cursor)


@router.post("/trades", status_code=201)
async def trade_add(body: TradeIn, claims: Who, services: Svc) -> dict[str, Any]:
    if not SLUG.match(body.slug):
        raise ApiError(422, "bad_slug", "A slug is lower case letters, digits and underscores")
    await require_permission(services, claims, "vendor:edit", {"trade": body.slug})
    async with services.db.tx() as tx:
        try:
            row = await store.add_trade(tx, body.slug, body.title)
        except store.StoreError as exc:
            raise _store_error(exc) from exc
    return {"slug": row["slug"], "title": row["title"]}
