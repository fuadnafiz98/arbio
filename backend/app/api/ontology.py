"""Operational Auto-Ontology Admin REST API (/api/v1/ontology/*). Role ``admin``."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.api.deps import ApiError, get_services, jsonable, require_permission
from app.identity.claims import ADMIN, Claims
from app.identity.scope import not_found
from app.ontology import discover as ontology_discover
from app.ontology import ground as ontology_ground
from app.ontology import learn as ontology_learn
from app.ontology import store as ontology_store
from app.ontology.schema import (
    CertifyIn,
    DiscoverIn,
    EdgeIn,
    OntologyKind,
    OntologyLearnIn,
    PredicateIn,
    SystemIn,
)
from app.rules import store as rule_store
from app.services import Services

router = APIRouter(prefix="/ontology", tags=["ontology"])

AdminClaims = Annotated[Claims, Depends(ADMIN)]
Svc = Annotated[Services, Depends(get_services)]


@router.get("/summary")
async def get_summary(claims: AdminClaims, services: Svc) -> dict:
    async with services.db.tx() as tx:
        return jsonable(await ontology_store.summary(tx))


@router.get("/predicates")
async def list_predicates(
    claims: AdminClaims,
    services: Svc,
    status: str | None = Query(default=None),
) -> dict:
    async with services.db.tx() as tx:
        rows = await ontology_store.list_predicates(tx, status=status)
    return jsonable({"items": [dict(r) for r in rows]})


@router.post("/predicates", status_code=201)
async def create_predicate(body: PredicateIn, claims: AdminClaims, services: Svc) -> dict:
    if body.status == "certified":
        await require_permission(
            services, claims, "ontology:certify", {"kind": "predicate", "slug": body.slug}, {}
        )
    async with services.db.tx() as tx:
        row = await ontology_store.upsert_predicate(
            tx,
            body,
            services=services,
            certified_by=claims.sub if body.status == "certified" else None,
        )
    return jsonable({"item": dict(row)})


@router.get("/systems")
async def list_systems(
    claims: AdminClaims,
    services: Svc,
    scope_id: str | None = Query(default=None),
    status: str | None = Query(default=None),
) -> dict:
    async with services.db.tx() as tx:
        rows = await ontology_store.list_systems(tx, scope_id=scope_id, status=status)
    return jsonable({"items": [dict(r) for r in rows]})


@router.post("/systems", status_code=201)
async def create_system(body: SystemIn, claims: AdminClaims, services: Svc) -> dict:
    if body.status == "certified":
        await require_permission(
            services,
            claims,
            "ontology:certify",
            {"kind": "system", "scope_id": body.scope_id, "system_kind": body.system_kind},
            {},
        )
    async with services.db.tx() as tx:
        row = await ontology_store.upsert_system(
            tx,
            body,
            services=services,
            certified_by=claims.sub if body.status == "certified" else None,
        )
    return jsonable({"item": dict(row)})


@router.get("/edges")
async def list_edges(
    claims: AdminClaims,
    services: Svc,
    from_key: str | None = Query(default=None),
    relation: str | None = Query(default=None),
    status: str | None = Query(default=None),
) -> dict:
    async with services.db.tx() as tx:
        rows = await ontology_store.list_edges(
            tx, from_key=from_key, relation=relation, status=status
        )
    return jsonable({"items": [dict(r) for r in rows]})


@router.post("/edges", status_code=201)
async def create_edge(body: EdgeIn, claims: AdminClaims, services: Svc) -> dict:
    if body.status == "certified":
        await require_permission(
            services,
            claims,
            "ontology:certify",
            {"kind": "edge", "from_key": body.from_key, "relation": body.relation},
            {},
        )
    async with services.db.tx() as tx:
        row = await ontology_store.upsert_edge(
            tx,
            body,
            services=services,
            certified_by=claims.sub if body.status == "certified" else None,
        )
    return jsonable({"item": dict(row)})


@router.post("/{kind}/{item_id}/certify")
async def certify_item(
    kind: OntologyKind,
    item_id: int,
    body: CertifyIn,
    claims: AdminClaims,
    services: Svc,
) -> dict:
    await require_permission(
        services,
        claims,
        "ontology:certify",
        {"kind": kind, "id": item_id, "action": body.action},
        {},
    )
    async with services.db.tx() as tx:
        try:
            result = await ontology_store.certify(tx, services, kind, item_id, body, by=claims.sub)
        except LookupError as exc:
            raise not_found(f"ontology_{kind}") from exc
        except ontology_store.OntologyError as exc:
            raise ApiError(exc.status, exc.code, exc.message) from exc
    return jsonable(result)


@router.post("/discover")
async def discover_ontology(
    claims: AdminClaims,
    services: Svc,
    body: DiscoverIn | None = None,
) -> dict:
    req = body or DiscoverIn()
    async with services.db.tx() as tx:
        result = await ontology_discover.run_discover(tx, services, sources=req.sources)
    return jsonable(result)


@router.post("/learn", status_code=201)
async def learn_ontology(body: OntologyLearnIn, claims: AdminClaims, services: Svc) -> dict:
    try:
        async with services.db.tx() as tx:
            result = await ontology_learn.propose_ontology_and_rule(
                tx,
                services,
                case_id=body.case_id,
                playbook_id=body.playbook_id,
                step=body.step,
                situation_type=body.situation_type,
                reason=body.reason,
                note=body.note,
                evidence_decision_ids=body.evidence_decision_ids,
                tool=body.tool,
                created_by=claims.sub,
            )
    except rule_store.RuleError as exc:
        raise ApiError(
            422, "invalid_rule", "Rule failed validation", {"errors": exc.errors}
        ) from exc
    except ontology_store.OntologyError as exc:
        raise ApiError(exc.status, exc.code, exc.message) from exc
    return jsonable(result)


@router.get("/unit/{unit_id}/effective")
async def unit_effective_graph(unit_id: str, claims: AdminClaims, services: Svc) -> dict:
    async with services.db.tx() as tx:
        graph = await ontology_ground.effective_unit_graph(tx, unit_id)
    if graph is None:
        raise not_found("unit")
    return jsonable(graph)
