"""The operations plan and its audited replan action."""

from typing import Annotated

from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel, Field

from app.api.deps import ApiError, get_services, jsonable, require_permission
from app.db.models import units
from app.identity.claims import ADMIN, Claims
from app.planning.read import projection
from app.planning.service import run
from app.services import Services

router = APIRouter(prefix="/operations/plan", tags=["operations plan"])

Svc = Annotated[Services, Depends(get_services)]
Admin = Annotated[Claims, Depends(ADMIN)]


class ReplanIn(BaseModel):
    unit_ids: list[str] = Field(default_factory=list, max_length=100)
    reason: str | None = Field(default=None, max_length=250)


@router.get("")
async def get_plan(services: Svc, _: Admin, unit_id: str | None = None):
    return jsonable(await projection(services, [unit_id] if unit_id else None))


@router.post("/replan")
async def replan(
    body: ReplanIn,
    services: Svc,
    claims: Admin,
    idempotency_key: Annotated[str | None, Header(max_length=120)] = None,
):
    await require_permission(services, claims, "planning:replan", {"unit_ids": body.unit_ids})
    if body.unit_ids:
        async with services.db.tx() as tx:
            known = set(
                await tx.scalars(
                    tx.select_cols(units, units.c.resource_id).where(
                        units.c.resource_id.in_(body.unit_ids),
                    )
                )
            )
        if unknown := sorted(set(body.unit_ids) - known):
            raise ApiError(404, "unknown_unit", "Some units do not exist", {"unit_ids": unknown})
    reason, _ = services.redactor.scrub(body.reason)
    row = await run(
        services,
        unit_ids=body.unit_ids,
        trigger=reason or "manual_replan",
        request_key=f"admin:{claims.sub}:{idempotency_key}" if idempotency_key else None,
    )
    return jsonable(await projection(services, body.unit_ids, run_id=row["id"]))
