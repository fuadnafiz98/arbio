"""Inventory REST API: manage in-room and extra inventory items and their allocations."""

from typing import Annotated, Literal

import sqlalchemy as sa
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from app.api.deps import ApiError, get_services, jsonable, page, require_permission
from app.db.models import inventory_allocations, inventory_items, properties, units
from app.db.session import Row, Tx
from app.identity.claims import Claims, require
from app.identity.scope import not_found, property_units
from app.inventory import service as inv_service
from app.inventory.service import InventoryError
from app.services import Services

router = APIRouter(prefix="/inventory", tags=["inventory"])

STAFF = require("admin", "property_manager")
StaffClaims = Annotated[Claims, Depends(STAFF)]
Svc = Annotated[Services, Depends(get_services)]
Limit = Annotated[int, Query(ge=1, le=500)]


async def _pm_allowed_scopes(tx: Tx, claims: Claims) -> set[tuple[str, str]] | None:
    if claims.role == "admin":
        return None
    u_ids = await property_units(tx, claims)
    allowed: set[tuple[str, str]] = {("unit", uid) for uid in u_ids}
    for pid in claims.property_ids:
        allowed.add(("property", pid))
        allowed.add(("building", pid))
        allowed.add(("unit", pid))
    if u_ids:
        u_rows = await tx.all(tx.select(units, units.c.resource_id.in_(u_ids)))
        for u in u_rows:
            if u["building_id"]:
                allowed.add(("building", u["building_id"]))
            if u["property_id"]:
                allowed.add(("property", u["property_id"]))
    return allowed


async def _check_scope(tx: Tx, claims: Claims, scope_type: str, scope_id: str) -> None:
    allowed = await _pm_allowed_scopes(tx, claims)
    if allowed is not None and (scope_type, scope_id) not in allowed:
        raise not_found("inventory item")


async def _validate_scope_exists(tx: Tx, scope_type: str, scope_id: str) -> None:
    if scope_type == "unit":
        if await tx.get(units, scope_id) is None:
            raise ApiError(404, "unknown_unit", f"Unknown unit {scope_id}")
    elif scope_type in ("building", "property"):
        row = await tx.get(properties, scope_id)
        if row is None or row["layer"] != scope_type:
            raise ApiError(404, f"unknown_{scope_type}", f"Unknown {scope_type} {scope_id}")


class CreateInventoryBody(BaseModel):
    scope_type: Literal["unit", "building", "property"]
    scope_id: str
    inventory_type: Literal["in_room", "extra"]
    name: str = Field(min_length=1, max_length=120)
    slug: str | None = None
    aliases: list[str] = []
    category: Literal["consumable", "reusable", "fixed"] | None = None
    quantity_total: int = Field(1, ge=0, le=1000)
    quantity_available: int | None = Field(default=None, ge=0, le=1000)
    status: Literal["available", "out_of_order", "out_of_stock", "unavailable"] = "available"
    location: str | None = Field(default=None, max_length=250)
    instructions: str | None = Field(default=None, max_length=1000)
    delivery_mode: Literal["in_room", "self_pickup", "staff_delivery"] | None = None
    requires_approval: bool | None = None
    fee_eur: float | None = Field(default=None, ge=0)
    notes: str | None = Field(default=None, max_length=1000)


class UpdateInventoryBody(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    inventory_type: Literal["in_room", "extra"] | None = None
    aliases: list[str] | None = None
    category: Literal["consumable", "reusable", "fixed"] | None = None
    quantity_total: int | None = Field(default=None, ge=0, le=1000)
    quantity_available: int | None = Field(default=None, ge=0, le=1000)
    quantity_delta: int | None = Field(default=None, ge=-1000, le=1000)
    status: Literal["available", "out_of_order", "out_of_stock", "unavailable"] | None = None
    location: str | None = Field(default=None, max_length=250)
    instructions: str | None = Field(default=None, max_length=1000)
    delivery_mode: Literal["in_room", "self_pickup", "staff_delivery"] | None = None
    requires_approval: bool | None = None
    fee_eur: float | None = Field(default=None, ge=0)
    notes: str | None = Field(default=None, max_length=1000)


class ReleaseAllocationBody(BaseModel):
    status: Literal["released", "returned", "expired"] = "released"
    reason: str | None = Field(default=None, max_length=500)


@router.get("")
async def list_items(
    claims: StaffClaims,
    services: Svc,
    unit_id: str | None = None,
    property_id: str | None = None,
    building_id: str | None = None,
    inventory_type: Literal["in_room", "extra"] | None = None,
    status: str | None = None,
    query: str | None = None,
    quantity: int = Query(1, ge=1, le=20),
    limit: Limit = 100,
    cursor: str | None = None,
) -> dict:
    async with services.db.tx() as tx:
        allowed = await _pm_allowed_scopes(tx, claims)
        if query and unit_id:
            if allowed is not None and ("unit", unit_id) not in allowed:
                raise not_found("unit")
            res = await inv_service.check_inventory(
                tx,
                unit_id=unit_id,
                query=query,
                quantity=quantity,
                inventory_type=inventory_type,
            )
            return jsonable(res)

        items = await inv_service.list_inventory(
            tx,
            unit_id=unit_id,
            property_id=property_id,
            building_id=building_id,
            inventory_type=inventory_type,
            status=status,
        )
        if allowed is not None:
            items = [it for it in items if (it["scope_type"], it["scope_id"]) in allowed]
        return jsonable(page(items, limit, cursor))


@router.post("", status_code=201)
async def create_inventory_item(
    body: CreateInventoryBody, claims: StaffClaims, services: Svc
) -> dict:
    await require_permission(
        services,
        claims,
        "inventory:edit",
        {"scope_type": body.scope_type, "scope_id": body.scope_id},
    )
    async with services.db.tx() as tx:
        await _check_scope(tx, claims, body.scope_type, body.scope_id)
        await _validate_scope_exists(tx, body.scope_type, body.scope_id)
        try:
            row = await inv_service.create_item(
                tx, body.model_dump(exclude_none=True), now=services.now()
            )
        except InventoryError as exc:
            raise ApiError(400, "invalid_inventory", str(exc)) from exc
        return jsonable(inv_service.item_view(row))


@router.get("/allocations")
async def list_allocations(
    claims: StaffClaims,
    services: Svc,
    item_id: int | None = None,
    case_id: int | None = None,
    reservation_id: str | None = None,
    unit_id: str | None = None,
    status: str | None = None,
    limit: Limit = 100,
    cursor: str | None = None,
) -> dict:
    async with services.db.tx() as tx:
        allowed = await _pm_allowed_scopes(tx, claims)
        where = []
        if item_id is not None:
            where.append(inventory_allocations.c.item_id == item_id)
        if case_id is not None:
            where.append(inventory_allocations.c.case_id == case_id)
        if reservation_id is not None:
            where.append(inventory_allocations.c.reservation_id == reservation_id)
        if unit_id is not None:
            where.append(inventory_allocations.c.unit_id == unit_id)
        if status is not None:
            where.append(inventory_allocations.c.status == status)
        rows = await tx.all(
            tx.select(inventory_allocations, *where).order_by(inventory_allocations.c.id.desc())
        )
        items_by_id: dict[int, Row] = {}
        item_ids = list({r["item_id"] for r in rows})
        if item_ids:
            for it in await tx.all(tx.select(inventory_items, inventory_items.c.id.in_(item_ids))):
                items_by_id[it["id"]] = it
        out = []
        for r in rows:
            it = items_by_id.get(r["item_id"])
            if allowed is not None:
                if it is None or (it["scope_type"], it["scope_id"]) not in allowed:
                    continue
            view = inv_service.allocation_view(r, item=it)
            if claims.role == "property_manager":
                # Keep property manager views free of reservation/guest identifiers.
                view["reservation_id"] = None
            out.append(view)
        return jsonable(page(out, limit, cursor))


@router.post("/allocations/{allocation_id}/release")
async def release_allocation_endpoint(
    allocation_id: int,
    body: ReleaseAllocationBody,
    claims: StaffClaims,
    services: Svc,
) -> dict:
    await require_permission(services, claims, "inventory:edit", {"allocation_id": allocation_id})
    async with services.db.tx() as tx:
        alloc = await tx.get(inventory_allocations, allocation_id)
        if alloc is None:
            raise not_found("inventory allocation")
        item = await tx.get(inventory_items, alloc["item_id"])
        if item is not None:
            await _check_scope(tx, claims, item["scope_type"], item["scope_id"])
        updated = await inv_service.release_allocation(
            tx,
            allocation_id,
            new_status=body.status,
            reason=body.reason,
            now=services.now(),
        )
        assert updated is not None
        item = await tx.get(inventory_items, updated["item_id"])
        return jsonable(inv_service.allocation_view(updated, item=item))


@router.post("/allocations/{allocation_id}/fulfill")
async def fulfill_allocation_endpoint(
    allocation_id: int,
    claims: StaffClaims,
    services: Svc,
) -> dict:
    await require_permission(services, claims, "inventory:edit", {"allocation_id": allocation_id})
    async with services.db.tx() as tx:
        alloc = await tx.get(inventory_allocations, allocation_id)
        if alloc is None:
            raise not_found("inventory allocation")
        item = await tx.get(inventory_items, alloc["item_id"])
        if item is not None:
            await _check_scope(tx, claims, item["scope_type"], item["scope_id"])
        if alloc["status"] not in ("approved", "fulfilled"):
            raise ApiError(
                409,
                "invalid_status",
                f"Allocation must be approved before fulfillment (currently {alloc['status']})",
            )
        updated = await tx.set(
            inventory_allocations,
            allocation_id,
            status="fulfilled",
            updated_at=services.now(),
        )
        assert updated is not None
        return jsonable(inv_service.allocation_view(updated, item=item))


@router.get("/{item_id}")
async def get_inventory_item(item_id: int, claims: StaffClaims, services: Svc) -> dict:
    async with services.db.tx() as tx:
        item = await tx.get(inventory_items, item_id)
        if item is None:
            raise not_found("inventory item")
        await _check_scope(tx, claims, item["scope_type"], item["scope_id"])
        allocs = await tx.all(
            tx.select(inventory_allocations, inventory_allocations.c.item_id == item_id).order_by(
                inventory_allocations.c.id.desc()
            )
        )
        alloc_views = []
        for a in allocs:
            v = inv_service.allocation_view(a, item=item)
            if claims.role == "property_manager":
                v["reservation_id"] = None
            alloc_views.append(v)
        return jsonable({**inv_service.item_view(item), "allocations": alloc_views})


@router.patch("/{item_id}")
async def update_inventory_item(
    item_id: int, body: UpdateInventoryBody, claims: StaffClaims, services: Svc
) -> dict:
    await require_permission(services, claims, "inventory:edit", {"item_id": item_id})
    async with services.db.tx() as tx:
        item = await tx.get(inventory_items, item_id)
        if item is None:
            raise not_found("inventory item")
        await _check_scope(tx, claims, item["scope_type"], item["scope_id"])
        try:
            updated = await inv_service.update_item(
                tx, item_id, body.model_dump(exclude_unset=True), now=services.now()
            )
        except InventoryError as exc:
            raise ApiError(400, "invalid_inventory", str(exc)) from exc
        assert updated is not None
        return jsonable(inv_service.item_view(updated))


@router.delete("/{item_id}")
async def delete_inventory_item(item_id: int, claims: StaffClaims, services: Svc) -> dict:
    await require_permission(services, claims, "inventory:edit", {"item_id": item_id})
    async with services.db.tx() as tx:
        item = await tx.get(inventory_items, item_id)
        if item is None:
            raise not_found("inventory item")
        await _check_scope(tx, claims, item["scope_type"], item["scope_id"])
        await tx.execute(
            sa.delete(inventory_items).where(
                inventory_items.c.organisation_id == tx.org,
                inventory_items.c.id == item_id,
            )
        )
        return {"deleted": item_id}
