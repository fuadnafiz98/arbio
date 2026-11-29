"""Admin home, undo, and the owner team's control of a fault's estimate (24.6, 17)."""

from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from pydantic import AwareDatetime, BaseModel

from app.api.deps import ApiError, get_services, jsonable, require_permission
from app.db.models import (
    OPEN_TICKET_STATUSES,
    access_codes,
    cases,
    decisions,
    facts,
    faults,
    feedback,
    knowledge_fixes,
    messages,
    outbound_calls,
    playbook_rules,
    playbook_versions,
    reply_drafts,
    tickets,
)
from app.faults import service as fault_service
from app.identity.claims import ADMIN, Claims
from app.services import Services
from app.tickets import service as ticket_service

router = APIRouter(tags=["admin"])
Admin = Annotated[Claims, Depends(ADMIN)]
Svc = Annotated[Services, Depends(get_services)]


@router.get("/admin")
async def home(services: Svc, claims: Admin) -> dict[str, Any]:
    now = services.now()
    async with services.db.tx() as tx:
        decisions_open = await tx.all(
            tx.select(
                tickets,
                tickets.c.type == "decision",
                tickets.c.status == "open",
                tickets.c.owner_type == "team",
            ).order_by(tickets.c.decide_by.nulls_last())
        )
        mine = [t for t in decisions_open if t["owner_ref"] == claims.team]
        drafts = await tx.all(
            tx.select(reply_drafts, reply_drafts.c.status == "needs_staff").order_by(
                reply_drafts.c.at
            )
        )
        handovers = await tx.all(
            tx.select(
                tickets,
                tickets.c.type == "handover",
                tickets.c.status.in_(OPEN_TICKET_STATUSES),
                tickets.c.owner_ref == (claims.team or ""),
            ).order_by(tickets.c.id)
        )
        done_for_you = await tx.all(
            tx.select(
                decisions,
                decisions.c.level == "notify",
                decisions.c.verdict == "done",
                decisions.c.undone_at.is_(None),
            )
            .order_by(decisions.c.at.desc())
            .limit(30)
        )
        others = await tx.all(
            tx.select(
                tickets,
                tickets.c.status.in_(OPEN_TICKET_STATUSES),
                tickets.c.owner_type.in_(("team", "vendor", "property_manager", "outside")),
                tickets.c.owner_ref != (claims.team or ""),
            )
            .order_by(tickets.c.due_at.nulls_last())
            .limit(60)
        )
        fixes = await tx.all(tx.select(knowledge_fixes, knowledge_fixes.c.status == "pending"))
        pb_drafts = await tx.all(
            tx.select(playbook_versions, playbook_versions.c.status == "draft")
        )
        rule_drafts = await tx.all(
            tx.select(playbook_rules, playbook_rules.c.status.in_(("draft", "shadow")))
        )
        stuck = await tx.all(
            tx.select(cases, cases.c.status == "open")
            .where(
                (cases.c.overdue.is_(True))
                | (cases.c.stuck.is_(True))
                | cases.c.flags.any("needs_person")
                | ((cases.c.first_reply_due_at.isnot(None)) & (cases.c.first_reply_due_at < now))
            )
            .order_by(cases.c.rank_band.asc(), cases.c.rank_score.desc(), cases.c.id.asc())
        )
        open_cases = await tx.all(tx.select(cases, cases.c.status == "open"))
    counts: dict[str, int] = {}
    counts_by_band: dict[str, int] = {"1": 0, "2": 0, "3": 0, "4": 0, "5": 0}
    for c in open_cases:
        counts[c["priority"]] = counts.get(c["priority"], 0) + 1
        b = str(c["rank_band"] or 3)
        counts_by_band[b] = counts_by_band.get(b, 0) + 1
    needs_you = (
        [
            {
                "kind": "decision",
                "ticket_id": t["id"],
                "title": t["title"],
                "due_at": t["decide_by"],
                "case_ids": t["case_ids"],
                "decision": t["decision"],
                "rank_band": t["rank_band"],
                "rank_score": t["rank_score"],
                "rank_reasons": list(t["rank_reasons"] or []),
            }
            for t in mine
        ]
        + [
            {
                "kind": "reply_draft",
                "draft_id": d["id"],
                "case_id": d["case_id"],
                "title": f"Reply draft for case {d['case_id']}",
                "due_at": d["at"],
                "rank_band": 3,
                "rank_score": 0,
                "rank_reasons": [],
            }
            for d in drafts
        ]
        + [
            {
                "kind": "handover",
                "ticket_id": t["id"],
                "title": t["title"],
                "case_id": t["case_id"],
                "due_at": t["due_at"],
                "rank_band": t["rank_band"],
                "rank_score": t["rank_score"],
                "rank_reasons": list(t["rank_reasons"] or []),
            }
            for t in handovers
        ]
    )
    needs_you.sort(
        key=lambda x: (x["rank_band"], -x["rank_score"], x["due_at"] is None, x["due_at"] or now)
    )
    return jsonable(
        {
            "needs_you": needs_you,
            "done_for_you": [
                {
                    "decision_id": d["id"],
                    "tool": d["tool"],
                    "case_id": d["case_id"],
                    "at": d["at"],
                    "undo_until": d["undo_until"],
                    "undoable": bool(d["undo_until"] and d["undo_until"] > now),
                }
                for d in done_for_you
            ],
            "with_other_teams": [
                {
                    "ticket_id": t["id"],
                    "title": t["title"],
                    "owner_type": t["owner_type"],
                    "owner_ref": t["owner_ref"],
                    "status": t["status"],
                    "due_at": t["due_at"],
                    "case_id": t["case_id"],
                    "rank_band": t["rank_band"],
                    "rank_score": t["rank_score"],
                    "rank_reasons": list(t["rank_reasons"] or []),
                }
                for t in others
            ],
            "to_review": {
                "knowledge_fixes": [{"id": f["id"], "source_ref": f["source_ref"]} for f in fixes],
                "playbook_drafts": [
                    {
                        "id": v["id"],
                        "playbook_id": v["playbook_id"],
                        "version": v["version"],
                        "status": v["status"],
                    }
                    for v in pb_drafts
                ],
                "rule_drafts": [
                    {
                        "id": r["id"],
                        "playbook_id": r["playbook_id"],
                        "step": r["step"],
                        "kind": r["kind"],
                        "status": r["status"],
                        "why": r["why"],
                    }
                    for r in rule_drafts
                ],
            },
            "stuck_cases": [
                {
                    "case_id": c["id"],
                    "title": c["title"],
                    "overdue": c["overdue"]
                    or bool(c["first_reply_due_at"] and c["first_reply_due_at"] < now),
                    "flags": c["flags"],
                    "first_reply_due_at": c["first_reply_due_at"],
                    "rank_band": c["rank_band"],
                    "rank_score": c["rank_score"],
                    "rank_reasons": list(c["rank_reasons"] or []),
                }
                for c in stuck
            ],
            "counts": counts,
            "counts_by_band": counts_by_band,
            "decisions_for_other_teams": len(decisions_open) - len(mine),
        }
    )


class UndoBody(BaseModel):
    reason: str


@router.post("/decisions/{decision_id}/undo")
async def undo(decision_id: int, body: UndoBody, services: Svc, claims: Admin) -> dict[str, Any]:
    from app.db.models import planning_work, reservations
    from app.planning.service import PlanningError, lock_calendar, move_turnover

    await require_permission(services, claims, "decision:undo")
    now = services.now()
    async with services.db.tx() as tx:
        await lock_calendar(tx)
        d = await tx.get(decisions, decision_id)
        if not d:
            raise ApiError(404, "not_found", "No such decision")
        if (
            d["tool"] in ("message_guest", "send_credential", "ask_clarifying_question")
            or not d["undo"]
        ):
            raise ApiError(
                409, "not_undoable", "This action cannot be undone (a sent message stays sent)"
            )
        if d["undone_at"]:
            raise ApiError(409, "already_undone", "Already undone")
        if not d["undo_until"] or d["undo_until"] < now:
            raise ApiError(409, "window_passed", "The undo window has passed")
        u = d["undo"]
        if move := u.get("planning_turnover"):
            job = await tx.get(tickets, u["ticket_id"])
            work = await tx.get(planning_work, u["ticket_id"])
            departure = await tx.get(reservations, move["reservation_id"])
            if (
                not job
                or not work
                or not departure
                or job["planned_at"] != datetime.fromisoformat(move["moved_to"])
                or departure["check_out_time"] != move["revised_checkout_time"]
            ):
                raise ApiError(409, "assignment_changed", "The approved checkout move has changed")
            try:
                await move_turnover(
                    tx,
                    services,
                    job,
                    work,
                    datetime.fromisoformat(move["planned_at"]),
                    move["check_out_time"],
                    by=claims.sub,
                    reason=body.reason,
                )
            except PlanningError as exc:
                raise ApiError(409, exc.code, str(exc)) from exc
        elif u.get("ticket_id") and u.get("restore"):
            t = await tx.get(tickets, u["ticket_id"])
            restore = {
                k: (datetime.fromisoformat(v) if k in ("planned_at",) and isinstance(v, str) else v)
                for k, v in u["restore"].items()
            }
            if "planned_at" in restore:
                restore["due_at"] = restore["planned_at"]
            await tx.set(tickets, u["ticket_id"], **restore, updated_at=now)
            await ticket_service.add_update(
                tx,
                u["ticket_id"],
                by=claims.sub,
                kind="change",
                body={"undone": body.reason},
                at=now,
            )
            if t:
                await ticket_service.notify_sessions(
                    tx, services, await tx.get(tickets, u["ticket_id"]), "undone", by=claims.sub
                )
        for mid in u.get("unhold_message_ids", []):
            await tx.set(messages, mid, held=False, delivery_status="scheduled")
        for rid in u.get("delete_access_codes", []):
            await tx.execute(tx.delete(access_codes, access_codes.c.resource_id == rid))
        for previous in u.get("restore_climate", []):
            from app.adapters import climate as climate_adapter

            await climate_adapter.restore(tx, previous, now)
        # Cancel any delayed outbound delivery waiting inside the undo window (section 5).
        cancelled = await tx.execute(
            tx.update(
                outbound_calls,
                outbound_calls.c.decision_id == decision_id,
                outbound_calls.c.status == "pending",
            ).values(status="cancelled")
        )
        await tx.set(decisions, decision_id, undone_at=now)
        await tx.insert(
            feedback,
            {
                "decision_id": decision_id,
                "case_id": d["case_id"],
                "from_type": "admin",
                "from_sub": claims.sub,
                "reason": "other",
                "note": f"undo: {body.reason}",
                "at": now,
            },
        )
    return {
        "decision_id": decision_id,
        "status": "undone",
        "cancelled_deliveries": cancelled.rowcount or 0,
    }


class EstimateBody(BaseModel):
    eta_at: AwareDatetime
    note: str | None = None


async def _owned_fault(tx: Any, claims: Claims, fault_id: int) -> Any:
    f = await tx.get(faults, fault_id)
    if not f:
        raise ApiError(404, "not_found", "No such fault")
    if f["owner_team"] and claims.team != f["owner_team"]:
        raise ApiError(403, "wrong_team", "Only the fault's owner team changes its estimate")
    return f


@router.post("/faults/{fault_id}/estimate")
async def set_estimate(
    fault_id: int, body: EstimateBody, services: Svc, claims: Admin
) -> dict[str, Any]:
    """The owner team confirms a (new) estimate; every affected stay hears about it."""
    async with services.db.tx() as tx:
        await _owned_fault(tx, claims, fault_id)
        f = await fault_service.set_eta(
            tx, services, fault_id, eta_at=body.eta_at, eta_status="confirmed", by=claims.sub
        )
        await tx.set(faults, fault_id, claimed_eta_at=None)
        fact = await tx.first(
            tx.select(facts, facts.c.subject == f"fault:{fault_id}", facts.c.attribute == "eta")
        )
        if fact:
            from app.facts.store import resolve

            await resolve(
                tx, fact["id"], body.eta_at.isoformat(), by=claims.sub, how="authoritative"
            )
        open_verify = await tx.all(
            tx.select(
                tickets,
                tickets.c.goal_key == f"verify:fault:{fault_id}:eta",
                tickets.c.status.in_(OPEN_TICKET_STATUSES),
            )
        )
        for t in open_verify:
            t = await ticket_service.transition(
                tx,
                services,
                t,
                "done_claimed",
                by=claims.sub,
                result={"note": body.note or "estimate confirmed"},
            )
            await tx.set(
                tickets,
                t["id"],
                proof=[
                    {
                        "kind": "staff_note",
                        "note": body.note or "estimate confirmed",
                        "by_role": "admin",
                    }
                ],
            )
            await ticket_service.transition(
                tx, services, await tx.get(tickets, t["id"]), "proven", by=claims.sub
            )
    return jsonable({"fault_id": fault_id, "eta_at": f["eta_at"], "eta_status": f["eta_status"]})


class CloseBody(BaseModel):
    note: str


@router.post("/faults/{fault_id}/close")
async def close_fault(
    fault_id: int, body: CloseBody, services: Svc, claims: Admin
) -> dict[str, Any]:
    async with services.db.tx() as tx:
        await _owned_fault(tx, claims, fault_id)
        f = await fault_service.close(tx, services, fault_id, by=claims.sub, proof="staff_note")
    return jsonable({"fault_id": fault_id, "status": f["status"]})
