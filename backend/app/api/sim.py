"""Simulation, identity and personas (plan section 24.15).

The /sim endpoints exist only when SIM_MODE=true, for roles admin and service.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from pydantic import AwareDatetime, BaseModel

from app.api.deps import ApiError, get_services
from app.db.models import people, reservations, units, vendor_workers, vendors
from app.identity.claims import ADMIN_OR_SERVICE, Claims, current_claims
from app.replay import sim
from app.services import Services

router = APIRouter(tags=["sim"])


def _sim_on(services: Services) -> None:
    if not services.settings.sim_mode:
        raise ApiError(404, "not_found", "Simulation is off")


class LoadBody(BaseModel):
    pack_path: str | None = None
    branch: dict[str, str] = {}


@router.post("/sim/load")
async def sim_load(
    services: Annotated[Services, Depends(get_services)],
    _: Annotated[Claims, Depends(ADMIN_OR_SERVICE)],
    body: LoadBody | None = None,
) -> dict[str, Any]:
    _sim_on(services)
    body = body or LoadBody()
    if body.pack_path:
        import anyio

        allowed_root = await anyio.Path(services.settings.pack_path.parent).resolve()
        resolved = await anyio.Path(body.pack_path).resolve()
        if not resolved.is_relative_to(allowed_root):
            raise ApiError(
                400, "bad_pack_path", "The pack must be inside the configured data folder"
            )
    out = await sim.load(services, pack_path=body.pack_path, branch=body.branch)
    async with services.db.tx() as tx:
        from app.db.models import findings

        found = await tx.all(tx.select(findings).order_by(findings.c.id))
    out["findings"] = [{"id": f["id"], "check": f["check"], "summary": f["summary"]} for f in found]
    return out


class AdvanceBody(BaseModel):
    to: AwareDatetime | None = None
    by_minutes: int | None = None
    to_next_event: bool = False
    # Same as the ``wait`` query parameter; the body wins when both are given.
    wait: bool | None = None


@router.post("/sim/advance")
async def sim_advance(
    body: AdvanceBody,
    services: Annotated[Services, Depends(get_services)],
    _: Annotated[Claims, Depends(ADMIN_OR_SERVICE)],
    wait: bool = Query(
        True,
        description="True drains both queues; false drains only live events and leaves "
        "background findings to the background workers",
    ),
) -> dict[str, Any]:
    _sim_on(services)
    background = wait if body.wait is None else body.wait
    try:
        return await sim.advance(
            services,
            to=body.to,
            by_minutes=body.by_minutes,
            to_next_event=body.to_next_event,
            background=background,
        )
    except ValueError as exc:
        raise ApiError(409, "bad_time", str(exc)) from exc


@router.post("/sim/reset")
async def sim_reset(
    services: Annotated[Services, Depends(get_services)],
    _: Annotated[Claims, Depends(ADMIN_OR_SERVICE)],
) -> dict[str, Any]:
    _sim_on(services)
    return await sim.reset(services)


@router.get("/sim/state")
async def sim_state(
    services: Annotated[Services, Depends(get_services)],
    _: Annotated[Claims, Depends(current_claims)],
) -> dict[str, Any]:
    if not services.settings.sim_mode:
        return {"now": services.now().isoformat(), "mode": "real"}
    return await sim.state(services)


@router.get("/sim/personas")
async def personas(services: Annotated[Services, Depends(get_services)]) -> dict[str, Any]:
    """Only in AUTH_MODE=dev: the identities the persona switcher can assume."""
    if services.settings.auth_mode != "dev":
        raise ApiError(404, "not_found", "Only in AUTH_MODE=dev")
    now = services.now()
    today = now.date()
    async with services.db.tx() as tx:
        staff = await tx.all(tx.select(people, people.c.type == "Employee"))
        owners = await tx.all(tx.select(people, people.c.type == "Owner"))
        rsv = await tx.all(
            tx.select(
                reservations,
                reservations.c.lifecycle_state.notin_(("cancelled", "expired", "no_show")),
                reservations.c.departure_date >= today,
            ).order_by(reservations.c.arrival_date)
        )
        unit_names = {u["resource_id"]: u["name"] for u in await tx.all(tx.select(units))}
        vrows = await tx.all(tx.select(vendors, vendors.c.status == "active"))
        workers = await tx.all(tx.select(vendor_workers))
    from app.ports.stubs.permission_stub import PermissionStub

    policy = PermissionStub(services.settings.config_path, services.now).policy
    owner_props: dict[str, list[str]] = {}
    for pid, rules in policy["properties"].items():
        for m in rules.get("managers", []):
            owner_props.setdefault(m["sub"], []).append(pid)
    out: list[dict[str, Any]] = []
    for s in staff:
        out.append(
            {
                "label": f"{s['name']} ({s['team']})",
                "claims": {
                    "role": "admin",
                    "sub": s["id"],
                    "name": s["name"],
                    "team": s["team"],
                    "step_up": True,
                    "language": (s["languages"] or ["en"])[0],
                },
            }
        )
    for r in rsv[:40]:
        out.append(
            {
                "label": f"Guest {r['guest_name']} ({unit_names.get(r['unit_id'])}, {r['arrival_date']:%d %b}–{r['departure_date']:%d %b})",
                "claims": {
                    "role": "guest",
                    "sub": f"guest:{r['resource_id']}",
                    "name": r["guest_first_name"],
                    "reservation_ids": [r["resource_id"]],
                    "verified": False,
                    "language": r["language"],
                },
            }
        )
    for v in vrows:
        out.append(
            {
                "label": f"Vendor {v['name']}",
                "claims": {
                    "role": "vendor",
                    "sub": f"vendor:{v['id']}",
                    "name": v["name"],
                    "vendor_id": v["id"],
                    "language": (v["languages"] or ["de"])[0],
                },
            }
        )
        for w in [w for w in workers if w["vendor_id"] == v["id"]]:
            out.append(
                {
                    "label": f"{w['name']} ({v['name']})",
                    "claims": {
                        "role": "vendor",
                        "sub": f"worker:{w['id']}",
                        "name": w["name"],
                        "vendor_id": v["id"],
                        "worker_id": w["id"],
                        "language": (w["languages"] or ["de"])[0],
                    },
                }
            )
    for o in owners:
        out.append(
            {
                "label": f"Owner {o['name']}",
                "claims": {
                    "role": "property_manager",
                    "sub": o["id"],
                    "name": o["name"],
                    "property_ids": owner_props.get(o["id"], []),
                    "language": (o["languages"] or ["de"])[0],
                },
            }
        )
    out.append({"label": "Replay service", "claims": {"role": "service", "sub": "replay"}})
    return {"items": out, "warning": "AUTH_MODE=dev: anyone can be anyone. Demo data only."}


@router.get("/me")
async def me(claims: Annotated[Claims, Depends(current_claims)]) -> dict[str, Any]:
    return claims.model_dump()


__all__ = ["router"]
