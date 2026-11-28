"""Playbooks and rules (plan section 24.10)."""

from typing import Annotated, Any, Literal

import sqlalchemy as sa
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.api.deps import ApiError, get_services, jsonable, require_permission
from app.db.models import decisions, playbook_rules, playbook_versions
from app.identity.claims import ADMIN, Claims
from app.playbooks import store
from app.rules import store as rule_store
from app.rules.schema import RuleIn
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


def _rule(r: Any) -> dict[str, Any]:
    return {
        "id": r["id"],
        "playbook_id": r["playbook_id"],
        "step": r["step"],
        "kind": r["kind"],
        "priority": r["priority"],
        "when": r["when"],
        "then": r["then"],
        "why": r["why"],
        "status": r["status"],
        "created_by": r["created_by"],
        "approved_by": r["approved_by"],
        "active_from_seq": r["active_from_seq"],
        "retired_at_seq": r["retired_at_seq"],
        "fired": r["fired"],
        "met_after": r["met_after"],
        "overridden": r["overridden"],
        "shadow_agree": r["shadow_agree"],
        "shadow_disagree": r["shadow_disagree"],
        "created_at": r["created_at"],
    }


async def _lane_shares(tx: Any) -> dict[str, dict[str, float]]:
    stmt = (
        sa.select(decisions.c.situation_type, decisions.c.lane, sa.func.count())
        .where(
            decisions.c.organisation_id == tx.org,
            decisions.c.situation_type.isnot(None),
            decisions.c.lane.in_(("rule", "constrained", "open")),
        )
        .group_by(decisions.c.situation_type, decisions.c.lane)
    )
    counts: dict[str, dict[str, int]] = {}
    for sit, lane, n in (await tx.execute(stmt)).all():
        counts.setdefault(sit, {"rule": 0, "constrained": 0, "open": 0})[lane] = int(n)
    out: dict[str, dict[str, float]] = {}
    for sit, c in counts.items():
        tot = sum(c.values()) or 1
        out[sit] = {k: round(v / tot, 3) for k, v in c.items()}
    return out


@router.get("/playbooks")
async def list_playbooks(services: Svc, _: Admin) -> dict[str, Any]:
    async with services.db.tx() as tx:
        shares = await _lane_shares(tx)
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
                    "situation_types": list(pb["situation_types"] or [pb["id"]]),
                    "active_version": active["version"] if active else None,
                    "uses": sum(v["uses"] for v in versions),
                    "met": sum(v["met"] for v in versions),
                    "corrections": sum(v["corrections"] for v in versions),
                    "drafts": sum(1 for v in versions if v["status"] == "draft"),
                    "lane_share": shares.get(
                        pb["id"], {"rule": 0.0, "constrained": 0.0, "open": 0.0}
                    ),
                }
            )
    return {"items": out, "next_cursor": None}


class PlaybookIn(BaseModel):
    id: str
    title: str
    scope: str
    owner_team: str
    situation_types: list[str] = Field(default_factory=list)
    body: dict[str, Any]


@router.post("/playbooks", status_code=201)
async def create_playbook(body: PlaybookIn, services: Svc, claims: Admin) -> dict[str, Any]:
    full = {
        **body.body,
        "id": body.id,
        "title": body.title,
        "scope": body.scope,
        "owner_team": body.owner_team,
        "situation_types": body.situation_types or body.body.get("situation_types") or [body.id],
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
    status: Literal["active", "retired"]


@router.post("/playbook-versions/{version_id}/status")
async def set_status(
    version_id: int, body: StatusIn, services: Svc, claims: Admin
) -> dict[str, Any]:
    async with services.db.tx() as tx:
        row = await tx.get(playbook_versions, version_id)
        if not row:
            raise ApiError(404, "not_found", "No such version")
        pb = next(p for p in await store.all_playbooks(tx) if p["id"] == row["playbook_id"])
        await require_permission(
            services,
            claims,
            "playbook:activate",
            {"playbook_id": pb["id"]},
            {"owner_team": pb["owner_team"], "actor_team": claims.team},
        )
        try:
            updated = await store.set_status(tx, version_id, body.status, by=claims.sub)
        except store.PlaybookError as exc:
            raise ApiError(409, "bad_transition", str(exc)) from exc
    return jsonable(_version(updated))


# --------------------------------------------------------------------------- rules (section 24.10)


@router.get("/playbooks/{playbook_id}/rules")
async def list_playbook_rules(
    playbook_id: str,
    services: Svc,
    _: Admin,
    step: str | None = None,
    kind: str | None = None,
    status: str | None = None,
) -> dict[str, Any]:
    async with services.db.tx() as tx:
        rows = await rule_store.list_rules(
            tx, playbook_id=playbook_id, step=step, kind=kind, status=status
        )
    return {"items": jsonable([_rule(r) for r in rows]), "next_cursor": None}


@router.get("/rules")
async def list_all_rules(
    services: Svc,
    _: Admin,
    kind: str | None = None,
    status: str | None = None,
    created_by: str | None = None,
) -> dict[str, Any]:
    async with services.db.tx() as tx:
        rows = await rule_store.list_rules(tx, kind=kind, status=status, created_by=created_by)
    return {"items": jsonable([_rule(r) for r in rows]), "next_cursor": None}


@router.get("/rules/{rule_id}")
async def get_rule(rule_id: int, services: Svc, _: Admin) -> dict[str, Any]:
    async with services.db.tx() as tx:
        row = await tx.get(playbook_rules, rule_id)
    if row is None:
        raise ApiError(404, "not_found", "No such rule")
    return jsonable({**_rule(row), "evidence": row["evidence"], "backtest": row["backtest"]})


@router.post("/rules", status_code=201)
async def create_rule_endpoint(body: RuleIn, services: Svc, claims: Admin) -> dict[str, Any]:
    async with services.db.tx() as tx:
        try:
            row = await rule_store.create_rule(
                tx, services, body, created_by="staff", status="draft", run_backtest=True
            )
        except rule_store.RuleError as exc:
            raise ApiError(
                422, "invalid_rule", "Rule failed validation", {"errors": exc.errors}
            ) from exc
    return jsonable({**_rule(row), "evidence": row["evidence"], "backtest": row["backtest"]})


class RuleStatusIn(BaseModel):
    status: Literal["shadow", "active", "retired"]
    endorse: bool = True


@router.post("/rules/{rule_id}/status")
async def set_rule_status(
    rule_id: int, body: RuleStatusIn, services: Svc, claims: Admin
) -> dict[str, Any]:
    async with services.db.tx() as tx:
        row = await tx.get(playbook_rules, rule_id)
        if row is None:
            raise ApiError(404, "not_found", "No such rule")
        owner_team = None
        if row["playbook_id"]:
            pb = next(
                (p for p in await store.all_playbooks(tx) if p["id"] == row["playbook_id"]), None
            )
            owner_team = pb["owner_team"] if pb else None
        await require_permission(
            services,
            claims,
            "playbook:activate" if body.status == "active" else "rule:update",
            {"rule_id": rule_id, "playbook_id": row["playbook_id"]},
            {"owner_team": owner_team, "actor_team": claims.team},
        )
        try:
            updated = await rule_store.set_status(
                tx,
                services,
                rule_id,
                body.status,
                by=claims.sub,
                endorsed_by_admin=body.endorse,
            )
        except rule_store.RuleError as exc:
            raise ApiError(exc.status, "bad_transition", str(exc), {"errors": exc.errors}) from exc
    return jsonable(
        {**_rule(updated), "evidence": updated["evidence"], "backtest": updated["backtest"]}
    )
