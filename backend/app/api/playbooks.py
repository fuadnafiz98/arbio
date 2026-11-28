"""Playbooks (plan section 24.10)."""

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.api.deps import ApiError, get_services, jsonable, require_permission
from app.db.models import playbook_versions
from app.identity.claims import ADMIN, Claims
from app.playbooks import store
from app.services import Services

router = APIRouter(tags=["playbooks"])
Admin = Annotated[Claims, Depends(ADMIN)]
Svc = Annotated[Services, Depends(get_services)]


def _version(v: Any) -> dict[str, Any]:
    return {
        "id": v["id"],
        "playbook_id": v["playbook_id"],
        "version": v["version"],
        "status": v["status"],
        "created_by": v["created_by"],
        "based_on": v["based_on"],
        "change_reason": v["change_reason"],
        "approved_by": v["approved_by"],
        "uses": v["uses"],
        "met": v["met"],
        "corrections": v["corrections"],
        "created_at": v["created_at"],
    }


@router.get("/playbooks")
async def list_playbooks(services: Svc, _: Admin) -> dict[str, Any]:
    async with services.db.tx() as tx:
        out = []
        for pb in await store.all_playbooks(tx):
            versions = await tx.all(
                tx.select(playbook_versions, playbook_versions.c.playbook_id == pb["id"])
            )
            active = next((v for v in versions if v["id"] == pb["active_version_id"]), None)
            out.append(
                {
                    "id": pb["id"],
                    "title": pb["title"],
                    "scope": pb["scope"],
                    "owner_team": pb["owner_team"],
                    "active_version": active["version"] if active else None,
                    "uses": sum(v["uses"] for v in versions),
                    "met": sum(v["met"] for v in versions),
                    "corrections": sum(v["corrections"] for v in versions),
                    "drafts": sum(1 for v in versions if v["status"] in ("draft", "trial")),
                }
            )
    return {"items": out, "next_cursor": None}


class PlaybookIn(BaseModel):
    id: str
    title: str
    scope: str
    owner_team: str
    body: dict[str, Any]


@router.post("/playbooks", status_code=201)
async def create_playbook(body: PlaybookIn, services: Svc, claims: Admin) -> dict[str, Any]:
    full = {
        **body.body,
        "id": body.id,
        "title": body.title,
        "scope": body.scope,
        "owner_team": body.owner_team,
    }
    async with services.db.tx() as tx:
        try:
            row = await store.create_playbook(tx, full, created_by=claims.sub)
        except store.PlaybookError as exc:
            raise ApiError(
                422, "invalid_playbook", "Playbook failed validation", {"errors": exc.errors}
            ) from exc
    return jsonable(_version(row))


@router.get("/playbooks/{playbook_id}/versions")
async def versions(playbook_id: str, services: Svc, _: Admin) -> dict[str, Any]:
    async with services.db.tx() as tx:
        rows = await tx.all(
            tx.select(playbook_versions, playbook_versions.c.playbook_id == playbook_id).order_by(
                playbook_versions.c.version
            )
        )
    if not rows:
        raise ApiError(404, "not_found", "No such playbook")
    return {"items": jsonable([_version(v) for v in rows]), "next_cursor": None}


@router.get("/playbook-versions/{version_id}")
async def get_version(
    version_id: int, services: Svc, _: Admin, diff: bool = False
) -> dict[str, Any]:
    async with services.db.tx() as tx:
        row = await tx.get(playbook_versions, version_id)
        if not row:
            raise ApiError(404, "not_found", "No such version")
        base = await tx.get(playbook_versions, row["based_on"]) if row["based_on"] else None
    out = {**_version(row), "body": row["body"], "evidence": row["evidence"]}
    if diff:
        out["diff"] = store.diff(base["body"] if base else {}, row["body"])
    return jsonable(out)


class VersionIn(BaseModel):
    body: dict[str, Any]
    based_on: int | None = None
    change_reason: str


@router.post("/playbooks/{playbook_id}/versions", status_code=201)
async def add_version(
    playbook_id: str, body: VersionIn, services: Svc, claims: Admin
) -> dict[str, Any]:
    async with services.db.tx() as tx:
        try:
            row = await store.add_version(
                tx,
                playbook_id,
                {**body.body, "id": playbook_id},
                based_on=body.based_on,
                change_reason=body.change_reason,
                created_by="staff",
            )
        except store.PlaybookError as exc:
            raise ApiError(
                422, "invalid_playbook", "Playbook failed validation", {"errors": exc.errors}
            ) from exc
    return jsonable(_version(row))


class StatusIn(BaseModel):
    status: Literal["trial", "active", "retired"]


@router.post("/playbook-versions/{version_id}/status")
async def set_status(
    version_id: int, body: StatusIn, services: Svc, claims: Admin
) -> dict[str, Any]:
    async with services.db.tx() as tx:
        row = await tx.get(playbook_versions, version_id)
        if not row:
            raise ApiError(404, "not_found", "No such version")
        pb = next(p for p in await store.all_playbooks(tx) if p["id"] == row["playbook_id"])
        action = "playbook:activate" if body.status == "active" else "playbook:trial"
        await require_permission(
            services,
            claims,
            action,
            {"playbook_id": pb["id"]},
            {"owner_team": pb["owner_team"], "actor_team": claims.team},
        )
        try:
            updated = await store.set_status(tx, version_id, body.status, by=claims.sub)
        except store.PlaybookError as exc:
            raise ApiError(409, "bad_transition", str(exc)) from exc
    return jsonable(_version(updated))
