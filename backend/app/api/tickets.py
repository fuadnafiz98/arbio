"""Tickets and decisions for admins (plan section 24.8)."""

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends
from pydantic import AwareDatetime, BaseModel

from app.api.deps import ApiError, get_services, jsonable, page, require_permission
from app.db.models import (
    OPEN_TICKET_STATUSES,
    feedback,
    planning_work,
    ticket_updates,
    tickets,
    units,
    vendors,
)
from app.db.session import Row
from app.identity.claims import ADMIN, Claims
from app.operating_lessons import corrections
from app.operating_lessons.routing import LOCK_REVIEW, REVIEW_KINDS
from app.planning.service import lock_calendar
from app.services import Services
from app.tickets import decisions as decision_tickets
from app.tickets import service as ticket_service
from app.tickets.proof import satisfies

router = APIRouter(tags=["tickets"])
Admin = Annotated[Claims, Depends(ADMIN)]
Svc = Annotated[Services, Depends(get_services)]


async def _summary(
    tx: Any, t: Any, unit_names: dict[str, str], vendor_names: dict[int, str]
) -> dict[str, Any]:
    blocked_by = []
    if t["depends_on"]:
        deps = await tx.all(
            tx.select(
                tickets,
                tickets.c.id.in_(t["depends_on"]),
                tickets.c.status.in_(OPEN_TICKET_STATUSES),
            )
        )
        blocked_by = [d["id"] for d in deps]
    owner_name = (
        vendor_names.get(int(t["owner_ref"]))
        if t["owner_type"] == "vendor" and str(t["owner_ref"]).isdigit()
        else t["owner_ref"]
    )
    out = {
        "id": t["id"],
        "type": t["type"],
        "kind": t["kind"],
        "title": t["title"],
        "owner_type": t["owner_type"],
        "owner_ref": t["owner_ref"],
        "owner_name": owner_name,
        "status": t["status"],
        "due_at": t["due_at"],
        "planned_at": t["planned_at"],
        "answer_by": t["answer_by"],
        "unit_id": t["unit_id"],
        "unit_name": unit_names.get(t["unit_id"] or ""),
        "case_id": t["case_id"],
        "case_ids": t["case_ids"],
        "fault_id": t["fault_id"],
        "depends_on": t["depends_on"],
        "blocked_by": blocked_by,
        "goal_key": t["goal_key"],
        "vendor_reason": t["vendor_reason"],
        "rank_band": t["rank_band"],
        "rank_score": t["rank_score"],
        "rank_reasons": list(t["rank_reasons"] or []),
        "source": t["source"],
        "updated_at": t["updated_at"],
    }
    if t["type"] == "decision":
        out["decision"] = t["decision"]
        out["result"] = t["result"]
    return out


@router.get("/tickets")
async def list_tickets(
    services: Svc,
    _: Admin,
    type: str | None = None,
    owner_type: str | None = None,
    owner_ref: str | None = None,
    status: str | None = None,
    case_id: int | None = None,
    unit: str | None = None,
    limit: int = 50,
    cursor: str | None = None,
) -> dict[str, Any]:
    async with services.db.tx() as tx:
        stmt = tx.select(tickets)
        if type:
            stmt = stmt.where(tickets.c.type == type)
        if owner_type:
            stmt = stmt.where(tickets.c.owner_type == owner_type)
        if owner_ref:
            stmt = stmt.where(tickets.c.owner_ref == owner_ref)
        if status == "open_any":
            stmt = stmt.where(tickets.c.status.in_(OPEN_TICKET_STATUSES))
        elif status:
            stmt = stmt.where(tickets.c.status == status)
        if case_id:
            stmt = stmt.where((tickets.c.case_id == case_id) | tickets.c.case_ids.any(case_id))
        if unit:
            stmt = stmt.where(tickets.c.unit_id == unit)
        rows = await tx.all(
            stmt.order_by(
                tickets.c.rank_band.asc(),
                tickets.c.rank_score.desc(),
                tickets.c.due_at.nulls_last(),
                tickets.c.id.desc(),
            ).limit(1000)
        )
        unit_names = {u["resource_id"]: u["name"] for u in await tx.all(tx.select(units))}
        vendor_names = {v["id"]: v["name"] for v in await tx.all(tx.select(vendors))}
        items = [await _summary(tx, t, unit_names, vendor_names) for t in rows]
    return page(jsonable(items), limit, cursor)


@router.get("/tickets/{ticket_id}")
async def get_ticket(ticket_id: int, services: Svc, _: Admin) -> dict[str, Any]:
    async with services.db.tx() as tx:
        t = await tx.get(tickets, ticket_id)
        if not t:
            raise ApiError(404, "not_found", "No such ticket")
        unit_names = {u["resource_id"]: u["name"] for u in await tx.all(tx.select(units))}
        vendor_names = {v["id"]: v["name"] for v in await tx.all(tx.select(vendors))}
        out = await _summary(tx, t, unit_names, vendor_names)
        updates = await tx.all(
            tx.select(ticket_updates, ticket_updates.c.ticket_id == ticket_id).order_by(
                ticket_updates.c.at, ticket_updates.c.id
            )
        )
    out.update(
        brief=t["brief"],
        candidates=t["candidates"],
        proof_type=t["proof_type"],
        proof=t["proof"],
        result=t["result"],
        decided_by=t["decided_by"],
        updates=[
            {"at": u["at"], "by": u["by"], "kind": u["kind"], "body": u["body"]} for u in updates
        ],
    )
    return jsonable(out)


class TicketIn(BaseModel):
    type: Literal["job", "handover", "outside_request"] = "handover"
    title: str
    brief: dict[str, Any] = {}
    owner_type: Literal["team", "vendor", "property_manager"] = "team"
    owner_ref: str
    unit_id: str | None = None
    case_id: int | None = None
    due_at: AwareDatetime | None = None


@router.post("/tickets", status_code=201)
async def create_ticket(body: TicketIn, services: Svc, claims: Admin) -> dict[str, Any]:
    await require_permission(services, claims, "ticket:create")
    async with services.db.tx() as tx:
        row, _ = await ticket_service.create(
            tx,
            services,
            type=body.type,
            title=body.title,
            owner_type=body.owner_type,
            owner_ref=body.owner_ref,
            case_id=body.case_id,
            unit_id=body.unit_id,
            brief=body.brief,
            due_at=body.due_at,
            source="person",
        )
        await ticket_service.add_update(
            tx,
            row["id"],
            by=claims.sub,
            kind="change",
            body={"created_by_person": claims.name},
            at=services.now(),
        )
        await ticket_service.notify_sessions(tx, services, row, "created", by=claims.sub)
    return jsonable(dict(row))


async def _ticket(tx: Any, ticket_id: int) -> Any:
    t = await tx.first(tx.select(tickets, tickets.c.id == ticket_id).with_for_update())
    if not t:
        raise ApiError(404, "not_found", "No such ticket")
    return t


async def _unmanaged_ticket(tx: Any, ticket_id: int) -> Any:
    await lock_calendar(tx)
    row = await _ticket(tx, ticket_id)
    if await tx.get(planning_work, ticket_id):
        raise ApiError(
            409, "planner_managed", "Use the Operations assignment workflow for this job"
        )
    return row


def _require_repair_authorization(ticket: Any) -> None:
    if not decision_tickets.repair_authorized(ticket):
        raise ApiError(409, "quote_required", "The repair quote needs approval before work")


def _require_completion_authority(ticket: Any, claims: Claims) -> None:
    if (
        ticket["type"] == "handover"
        and ticket["owner_type"] == "team"
        and ticket["owner_ref"] != claims.team
    ):
        raise ApiError(403, "wrong_team", "Only the owning team can complete this handover")
    _require_repair_authorization(ticket)
    if ticket["kind"] in REVIEW_KINDS and ticket["status"] not in ("accepted", "done_claimed"):
        raise ApiError(409, "assignment_not_accepted", "Accept the handover before recording proof")


class AcceptBody(BaseModel):
    planned_at: AwareDatetime | None = None


@router.post("/tickets/{ticket_id}/accept")
async def accept(
    ticket_id: int, services: Svc, claims: Admin, body: AcceptBody | None = None
) -> dict[str, Any]:
    async with services.db.tx() as tx:
        t = await _unmanaged_ticket(tx, ticket_id)
        if t["owner_type"] != "team" or t["owner_ref"] != claims.team:
            raise ApiError(403, "wrong_team", "Only the owning team accepts a hand-over")
        _require_repair_authorization(t)
        if t["status"] not in ("open", "offered"):
            raise ApiError(409, "already_accepted", f"Ticket is {t['status']}")
        t = await ticket_service.transition(
            tx,
            services,
            t,
            "accepted",
            by=claims.sub,
            accepted_by=claims.name or claims.sub,
            accepted_at=services.now(),
            planned_at=body.planned_at if body else None,
        )
        await ticket_service.notify_sessions(tx, services, t, "accepted", by=claims.sub)
    return {"id": ticket_id, "status": t["status"]}


class ReasonBody(BaseModel):
    reason: str | None = None
    note: str | None = None


@router.post("/tickets/{ticket_id}/decline")
async def decline(ticket_id: int, body: ReasonBody, services: Svc, claims: Admin) -> dict[str, Any]:
    async with services.db.tx() as tx:
        t = await _unmanaged_ticket(tx, ticket_id)
        if t["status"] not in ("open", "offered", "accepted"):
            raise ApiError(409, "bad_state", f"Ticket is {t['status']}")
        fields: dict[str, Any] = {}
        status = "open"
        if t["kind"] in REVIEW_KINDS:
            if t["owner_ref"] != claims.team:
                raise ApiError(403, "wrong_team", "Only the owning team may decline this handover")
            status = "on_hold"
            fields.update(accepted_by=None, accepted_at=None, planned_at=None)
        t = await ticket_service.transition(tx, services, t, status, by=claims.sub, **fields)
        await ticket_service.add_update(
            tx,
            ticket_id,
            by=claims.sub,
            kind="note",
            body={"declined": body.reason},
            at=services.now(),
        )
        await ticket_service.notify_sessions(
            tx, services, t, "declined", by=claims.sub, extra={"reason": body.reason}
        )
    return {"id": ticket_id, "status": t["status"]}


def _completion_note(ticket: Row, services: Services, note: str | None) -> str | None:
    if ticket["kind"] not in REVIEW_KINDS:
        return note
    if not (note or "").strip():
        raise ApiError(422, "proof_required", "Describe the completed work")
    return services.redactor.scrub(note)[0]


class DoneBody(BaseModel):
    note: str
    eta: AwareDatetime | None = None


@router.post("/tickets/{ticket_id}/done")
async def done(ticket_id: int, body: DoneBody, services: Svc, claims: Admin) -> dict[str, Any]:
    async with services.db.tx() as tx:
        t = await _unmanaged_ticket(tx, ticket_id)
        _require_completion_authority(t, claims)
        note = _completion_note(t, services, body.note)
        if t["status"] not in ("open", "accepted", "blocked", "offered"):
            raise ApiError(409, "bad_state", f"Ticket is {t['status']}")
        t = await ticket_service.transition(
            tx, services, t, "done_claimed", by=claims.sub, result={"note": note}
        )
        proof = {"kind": "staff_note", "note": note, "by_role": "admin"}
        t = await tx.set(tickets, ticket_id, proof=list(t["proof"] or []) + [proof])
        if satisfies(t["proof_type"] or "staff_note", proof) and t["type"] != "job":
            t = await ticket_service.transition(tx, services, t, "proven", by=claims.sub)
        await ticket_service.notify_sessions(
            tx, services, t, t["status"], by=claims.sub, extra={"note": note[:300]}
        )
    return {"id": ticket_id, "status": t["status"]}


class ProofBody(BaseModel):
    kind: Literal["photo", "staff_note", "reading"]
    url: str | None = None
    note: str | None = None
    reading: dict[str, Any] | None = None


@router.post("/tickets/{ticket_id}/proof")
async def proof(ticket_id: int, body: ProofBody, services: Svc, claims: Admin) -> dict[str, Any]:
    from app.ingest import credentials as vault_store

    async with services.db.tx() as tx:
        t = await _unmanaged_ticket(tx, ticket_id)
        _require_completion_authority(t, claims)
        item: dict[str, Any] = {"kind": body.kind, "by_role": "admin"}
        if body.kind == "photo":
            item["url"] = body.url
        elif body.kind == "staff_note":
            item["note"] = _completion_note(t, services, body.note)
        else:
            handle = (t["brief"] or {}).get("handle")
            code = (body.reading or {}).get("code")
            if not handle or not code:
                raise ApiError(
                    422, "bad_reading", "A reading needs a fact-check ticket and reading.code"
                )
            result = await vault_store.confirm_by_reading(
                tx, services.vault, handle, str(code), by=claims.sub
            )
            item["match"] = result == "confirmed"  # the value itself is never stored
        t = await tx.set(tickets, ticket_id, proof=list(t["proof"] or []) + [item])
        if satisfies(t["proof_type"], item) and t["status"] in (
            "done_claimed",
            "accepted",
            "open",
            "blocked",
        ):
            if t["status"] != "done_claimed":
                t = await ticket_service.transition(tx, services, t, "done_claimed", by=claims.sub)
            t = await ticket_service.transition(tx, services, t, "proven", by=claims.sub)
        await ticket_service.notify_sessions(tx, services, t, "proof", by=claims.sub)
    return {"id": ticket_id, "status": t["status"], "proof_accepted": t["status"] == "proven"}


class ReassignBody(BaseModel):
    owner_type: Literal["team", "vendor", "property_manager"]
    owner_ref: str
    reason: str
    scope: Literal["once", "property"] | None = None


@router.post("/tickets/{ticket_id}/reassign")
async def reassign(
    ticket_id: int, body: ReassignBody, services: Svc, claims: Admin
) -> dict[str, Any]:
    await require_permission(services, claims, "ticket:reassign")
    async with services.db.tx() as tx:
        t = await _unmanaged_ticket(tx, ticket_id)
        if t["kind"] in REVIEW_KINDS:
            if t["kind"] == LOCK_REVIEW and body.scope is None:
                raise ApiError(
                    409, "assignment_correction_required", "Choose the assignment correction scope"
                )
            owner_ref, reason = body.owner_ref.strip(), body.reason.strip()
            if body.owner_type != "team" or not 1 <= len(owner_ref) <= 100:
                raise ApiError(422, "team_required", "Choose an eligible team")
            if not 1 <= len(reason) <= 1000:
                raise ApiError(422, "reason_required", "Enter a reason of up to 1,000 characters")
            t, unit = await corrections.work_ticket(tx, ticket_id)
            t, correction = await corrections.correct(
                tx,
                services,
                claims,
                t,
                unit,
                owner_ref=owner_ref,
                reason=reason,
                scope=body.scope or "once",
            )
            return jsonable(
                {
                    "id": ticket_id,
                    "status": t["status"],
                    "feedback": "wrong_team",
                    "assignment": await corrections.assignment_view(
                        tx, services, t, unit, correction
                    ),
                }
            )
        if body.scope == "property":
            raise ApiError(422, "scope_not_supported", "This ticket cannot teach a property lesson")
        reason = (
            "wrong_vendor"
            if t["owner_type"] == "vendor" and body.owner_type == "vendor"
            else "wrong_team"
        )
        excluded = list(t["excluded_vendor_ids"] or [])
        if t["owner_type"] == "vendor" and str(t["owner_ref"]).isdigit():
            excluded.append(int(t["owner_ref"]))
        status = "offered" if body.owner_type == "vendor" else "open"
        t = await ticket_service.transition(
            tx,
            services,
            t,
            status if status in ticket_service.ALLOWED.get(t["status"], set()) else t["status"],
            by=claims.sub,
            owner_type=body.owner_type,
            owner_ref=body.owner_ref,
            excluded_vendor_ids=sorted(set(excluded)),
        )
        await tx.insert(
            feedback,
            {
                "ticket_id": ticket_id,
                "case_id": t["case_id"],
                "from_type": "admin",
                "from_sub": claims.sub,
                "reason": reason,
                "note": body.reason,
                "at": services.now(),
            },
        )
        await ticket_service.add_update(
            tx,
            ticket_id,
            by=claims.sub,
            kind="change",
            body={"reassigned_to": body.owner_ref, "reason": body.reason},
            at=services.now(),
        )
        await ticket_service.notify_sessions(tx, services, t, "reassigned", by=claims.sub)
    return {"id": ticket_id, "status": t["status"], "feedback": reason}


@router.post("/tickets/{ticket_id}/decide")
async def decide(
    ticket_id: int, body: dict[str, Any], services: Svc, claims: Admin
) -> dict[str, Any]:
    async with services.db.tx() as tx:
        t = await tx.get(tickets, ticket_id)
        if not t or t["type"] != "decision":
            raise ApiError(404, "not_found", "No such decision")
        if t["kind"] == "guest_consent":
            raise ApiError(403, "wrong_role", "The guest answers this on the guest dashboard")
        if t["kind"] == "owner_consent" and not str(claims.team or "").startswith(
            "property_management"
        ):
            raise ApiError(
                403,
                "wrong_team",
                "Only Property Management records an owner's consent after a call",
            )
        try:
            out = await decision_tickets.decide(tx, services, ticket_id, claims, body)
        except decision_tickets.DecisionRefused as exc:
            raise ApiError(exc.status, exc.code, str(exc), exc.details) from exc
    return out


__all__ = ["router"]
