"""Cases, sessions, faults and decisions; takeover and live assist (plan sections 20, 24.7).

Role ``admin``. The reads give a person everything about a case on one screen. The
writes are how a person takes over a conversation: in ``person`` mode the assist panel
runs beside it, the person's messages go through the same code checks as an agent reply
(a failed check is a warning they can acknowledge; a credential is always refused), and
each message becomes a ``staff_message`` event with any promise in it extracted.
"""

import uuid
from datetime import datetime
from typing import Annotated, Any

import sqlalchemy as sa
from fastapi import APIRouter, Depends, Header, Query
from pydantic import BaseModel, Field

from app.agent.session import append, ensure, transcript
from app.api.deps import ApiError, get_services, jsonable, page, require_permission
from app.assist import tips
from app.assist.panel import answer_question, assist_turn, current_items
from app.cases.service import note_reply
from app.db.models import (
    OPEN_TICKET_STATUSES,
    agent_sessions,
    assignment_corrections,
    assist_items,
    cases,
    decisions,
    events,
    faults,
    feedback,
    impacts,
    messages,
    needs,
    pending_calls,
    playbook_versions,
    promises,
    reply_drafts,
    reservations,
    style_examples,
    ticket_links,
    tickets,
    units,
)
from app.db.session import Row, Tx
from app.events.envelope import internal
from app.events.queue import enqueue
from app.events.stream import Audience
from app.identity.claims import ADMIN, Claims
from app.ingest.credentials import known_values
from app.messages.store import conversation_for, guest_thread, send_outbound
from app.operating_lessons.corrections import can_reclassify_handover, eligible_assignment_source
from app.replies.checks import code_checks, credential_in_text, failed, promised_times
from app.replies.pipeline import log_reply, previous_texts
from app.services import Services

router = APIRouter(tags=["cases"])

AdminClaims = Annotated[Claims, Depends(ADMIN)]
Svc = Annotated[Services, Depends(get_services)]
Limit = Annotated[int, Query(ge=1, le=500)]


class TakeoverBody(BaseModel):
    reason: str | None = None
    force: bool = False


class ReleaseBody(BaseModel):
    note: str = ""


class StaffMessageBody(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    from_suggestion_id: int | None = None
    acknowledge_warnings: bool = False


class NoteBody(BaseModel):
    text: str = Field(min_length=1, max_length=4000)


class AskBody(BaseModel):
    question: str = Field(min_length=1, max_length=1000)


class DismissBody(BaseModel):
    reason: str | None = None


# ----------------------------------------------------------------------------- helpers


async def _case(tx: Tx, case_id: int) -> Row:
    row = await tx.get(cases, case_id)
    if row is None:
        raise ApiError(404, "not_found", "No such case")
    return row


def _scrub(services: Services, text: str | None) -> str | None:
    """Credentials appear as handles only, even if one slipped into a stored text."""
    return services.redactor.scrub(text)[0] if text else text


def _iso(value: Any) -> str | None:
    from app.timeutil import format_utc

    return format_utc(value) if isinstance(value, datetime) else jsonable(value)


def _case_head(case: Row) -> dict[str, Any]:
    return {
        "id": case["id"],
        "title": case["title"],
        "status": case["status"],
        "priority": case["priority"],
        "rank_band": case["rank_band"],
        "rank_score": case["rank_score"],
        "rank_reasons": list(case["rank_reasons"] or []),
        "ranked_at": _iso(case["ranked_at"]),
        "mode": case["mode"],
        "behind_person": case["behind_person_name"] or case["behind_person"],
        "behind_person_sub": case["behind_person"],
        "behind_team": case["behind_team"],
        "taken_over_at": _iso(case["taken_over_at"]),
        "first_reply_due_at": _iso(case["first_reply_due_at"]),
        "next_update_due_at": _iso(case["next_update_due_at"]),
        "last_guest_message_at": _iso(case["last_guest_message_at"]),
        "last_reply_at": _iso(case["last_reply_at"]),
        "overdue": case["overdue"],
        "stuck": case["stuck"],
        "staff_actions": case["staff_actions"],
        "flags": list(case["flags"] or []),
        "created_at": _iso(case["created_at"]),
        "updated_at": _iso(case["updated_at"]),
        "closed_at": _iso(case["closed_at"]),
    }


def _ticket(t: Row) -> dict[str, Any]:
    return {
        "id": t["id"],
        "type": t["type"],
        "kind": t["kind"],
        "title": t["title"],
        "owner_type": t["owner_type"],
        "owner_ref": t["owner_ref"],
        "status": t["status"],
        "need_id": t["need_id"],
        "fault_id": t["fault_id"],
        "due_at": _iso(t["due_at"]),
        "planned_at": _iso(t["planned_at"]),
        "decide_by": _iso(t["decide_by"]),
        "updated_at": _iso(t["updated_at"]),
    }


# ----------------------------------------------------------------------------- reads


@router.get("/cases")
async def list_cases(
    services: Svc,
    _: AdminClaims,
    status: str | None = None,
    priority: str | None = None,
    rank_band: int | None = None,
    mode: str | None = None,
    team: str | None = None,
    unit: str | None = None,
    q: str | None = None,
    limit: Limit = 50,
    cursor: str | None = None,
) -> dict[str, Any]:
    async with services.db.tx() as tx:
        stmt = tx.select(cases)
        if status:
            stmt = stmt.where(cases.c.status == status)
        if priority:
            stmt = stmt.where(cases.c.priority == priority)
        if rank_band is not None:
            stmt = stmt.where(cases.c.rank_band == rank_band)
        if mode:
            stmt = stmt.where(cases.c.mode == mode)
        if unit:
            stmt = stmt.where(cases.c.unit_id == unit)
        rows = await tx.all(stmt)
        ids = [r["id"] for r in rows]
        rsv_ids = [r["reservation_id"] for r in rows if r["reservation_id"]]
        rsvs = {
            r["resource_id"]: r
            for r in await tx.all(tx.select(reservations, reservations.c.resource_id.in_(rsv_ids)))
        }
        unit_names = {
            u["resource_id"]: u["name"]
            for u in await tx.all(
                tx.select(
                    units, units.c.resource_id.in_([r["unit_id"] for r in rows if r["unit_id"]])
                )
            )
        }
        open_needs = await tx.all(
            tx.select(needs, needs.c.case_id.in_(ids or [0]), needs.c.status == "open")
        )
        open_tickets = await tx.all(
            tx.select(tickets, tickets.c.status.in_(OPEN_TICKET_STATUSES)).where(
                sa.or_(tickets.c.case_id.in_(ids or [0]), tickets.c.case_ids.overlap(ids or [0]))
            )
        )
        open_promises = await tx.all(
            tx.select(promises, promises.c.case_id.in_(ids or [0]), promises.c.status == "open")
        )
    items = []
    for c in rows:
        cid = c["id"]
        c_needs = [n for n in open_needs if n["case_id"] == cid]
        c_tickets = [t for t in open_tickets if t["case_id"] == cid or cid in (t["case_ids"] or [])]
        waiting = [n["waiting_on"] for n in c_needs if n["waiting_on"]]
        waiting += [t["owner_ref"] for t in c_tickets]
        if team and team not in waiting:
            continue
        rsv = rsvs.get(c["reservation_id"])
        guest = rsv["guest_name"] if rsv else c["title"]
        unit_name = unit_names.get(c["unit_id"])
        if q:
            hay = " ".join(
                str(x or "") for x in (guest, unit_name, c["reservation_id"], c["title"])
            )
            if q.lower() not in hay.lower():
                continue
        deadlines = [c["first_reply_due_at"], c["next_update_due_at"]]
        deadlines += [p["due_at"] for p in open_promises if p["case_id"] == cid]
        deadlines = [d for d in deadlines if d]
        items.append(
            {
                "id": cid,
                "guest_name": guest,
                "unit_name": unit_name,
                "unit_id": c["unit_id"],
                "reservation_id": c["reservation_id"],
                "status": c["status"],
                "priority": c["priority"],
                "rank_band": c["rank_band"],
                "rank_score": c["rank_score"],
                "rank_reasons": list(c["rank_reasons"] or []),
                "mode": c["mode"],
                "open_needs": len(c_needs),
                "waiting_on": list(dict.fromkeys(waiting)),
                "next_deadline_at": min(deadlines) if deadlines else None,
                "behind_person": c["behind_person_name"] or c["behind_person"],
                "overdue": c["overdue"],
                "stuck": c["stuck"],
                "updated_at": c["updated_at"],
                "_created": c["created_at"],
            }
        )
    far = datetime.max.replace(tzinfo=services.now().tzinfo)
    # Section 7: ordered by band ASC, score DESC, older case first, then lower id.
    items.sort(key=lambda i: (i["rank_band"], -i["rank_score"], i["_created"] or far, i["id"]))
    for i in items:
        i.pop("_created")
    return page(jsonable(items), limit, cursor)


@router.get("/cases/{case_id}")
async def get_case(case_id: int, services: Svc, _: AdminClaims) -> dict[str, Any]:
    async with services.db.tx() as tx:
        case = await _case(tx, case_id)
        ctx = await tips.load_context(tx, services, case)
        versions = {
            v["id"]: v["version"]
            for v in await tx.all(
                tx.select(
                    playbook_versions,
                    playbook_versions.c.id.in_(
                        [n["playbook_version_id"] for n in ctx.needs if n["playbook_version_id"]]
                        or [0]
                    ),
                )
            )
        }
        pending = (
            await tx.all(
                tx.select(
                    pending_calls,
                    pending_calls.c.session_id == ctx.session_id,
                    pending_calls.c.resolved_at.is_(None),
                ).order_by(pending_calls.c.created_at)
            )
            if ctx.session_id
            else []
        )
        latest = await tx.all(
            tx.select(decisions, decisions.c.case_id == case_id)
            .order_by(decisions.c.at.desc(), decisions.c.id.desc())
            .limit(10)
        )
        card = tips.card(ctx)
        held = {
            ticket["id"]: ticket["need_id"]
            for ticket in ctx.tickets
            if can_reclassify_handover(ticket)
        }
        corrected = (
            set(
                await tx.scalars(
                    tx.select_cols(assignment_corrections, assignment_corrections.c.ticket_id)
                    .where(assignment_corrections.c.ticket_id.in_(held))
                    .distinct()
                )
            )
            if held
            else set()
        )
        reclassifiable = {
            need_id for ticket_id, need_id in held.items() if ticket_id not in corrected
        }
        unclassified = [
            need
            for need in ctx.needs
            if need["source_event_id"]
            and (not need["assignment_identity"] or need["id"] in reclassifiable)
        ]
        source_ids = {n["source_event_id"] for n in unclassified}
        sources = (
            {
                event["id"]: event
                for event in await tx.all(tx.select(events, events.c.id.in_(source_ids)))
            }
            if source_ids
            else {}
        )
        assignment_sources = {}
        for need in unclassified:
            source = sources.get(need["source_event_id"])
            if eligible_assignment_source(case, ctx.unit, need, source):
                assignment_sources[need["id"]] = source["text"]
    rsv, unit = ctx.rsv, ctx.unit
    return jsonable(
        {
            "case": _case_head(case),
            "mode": case["mode"],
            "stay": {
                "reservation_id": rsv["resource_id"],
                "guest_name": rsv["guest_name"],
                "first_name": rsv["guest_first_name"],
                "unit_id": rsv["unit_id"],
                "unit_name": unit["name"] if unit else None,
                "arrival": rsv["arrival_date"],
                "departure": rsv["departure_date"],
                "check_in_time": rsv["check_in_time"],
                "check_out_time": rsv["check_out_time"],
                "language": rsv["language"],
                "verified": rsv["identity_verified"],
                "num_guests": rsv["num_guests"],
                "channel": rsv["channel"],
                "lifecycle_state": rsv["lifecycle_state"],
            }
            if rsv
            else None,
            "needs": [
                {
                    "id": n["id"],
                    "summary": n["summary"],
                    "situation_type": n["situation_type"],
                    "status": n["status"],
                    "playbook": n["playbook_id"],
                    "playbook_version": versions.get(n["playbook_version_id"]),
                    "ruleset_seq": n["ruleset_seq"],
                    "step": n["step_id"] or n["step"],
                    "lane": n["lane"],
                    "waiting_on": n["waiting_on"],
                    "proof": n["proof"],
                    "proof_seen": n["proof_seen"],
                    "hypothesis": n["hypothesis"],
                    "assignment_source_text": assignment_sources.get(n["id"]),
                    "fault_id": n["fault_id"],
                    "flags": list(n["flags"] or []),
                }
                for n in ctx.needs
            ],
            "tickets": [_ticket(t) for t in ctx.tickets],
            "pending": [
                {
                    "id": p["id"],
                    "waiting_for": p["waiting_for"],
                    "ticket_id": p["ref_id"],
                    "tool": p["tool"],
                    "since": p["created_at"],
                }
                for p in pending
            ],
            "promises": [
                {
                    "id": p["id"],
                    "text": p["text"],
                    "to_whom": p["to_whom"],
                    "due_at": p["due_at"],
                    "status": p["status"],
                    "made_by": p["made_by"],
                }
                for p in ctx.promises
            ],
            "faults": [
                {
                    "id": f["id"],
                    "symptom": f["symptom"],
                    "title": f["title"],
                    "kind": f["kind"],
                    "status": f["status"],
                    "state": f["state"],
                    "eta_at": f["eta_at"],
                    "eta_status": f["eta_status"],
                    "claimed_eta_at": f["claimed_eta_at"],
                    "owner_team": f["owner_team"],
                    "owner_party": f["owner_party"],
                    "source_ref": f["source_ref"],
                }
                for f in ctx.faults
            ],
            "facts": [
                {
                    "id": f["id"],
                    "subject": f["subject"],
                    "attribute": f["attribute"],
                    "status": f["status"],
                    "sources": len(f["sources"]),
                    # A credential fact holds its handle, never the value.
                    "value": f["value"] if f["is_credential"] or f["status"] == "claimed" else None,
                    "is_credential": f["is_credential"],
                    "values": []
                    if f["is_credential"]
                    else [
                        {
                            "value": s["value"],
                            "source_type": s["source_type"],
                            "source_ref": s["source_ref"],
                        }
                        for s in f["sources"]
                    ],
                }
                for f in ctx.facts
                if f["status"] != "confirmed"
            ],
            "session_id": ctx.session_id,
            "latest_decisions": [
                {
                    "id": d["id"],
                    "at": d["at"],
                    "decided": d["decided"],
                    "level": d["level"],
                    "verdict": d["verdict"],
                    "tool": d["tool"],
                    "actor": d["actor"],
                }
                for d in latest
            ],
            **card,
        }
    )


@router.get("/cases/{case_id}/messages")
async def case_messages(
    case_id: int, services: Svc, _: AdminClaims, limit: Limit = 200, cursor: str | None = None
) -> dict[str, Any]:
    async with services.db.tx() as tx:
        case = await _case(tx, case_id)
        if case["reservation_id"]:
            rows = await guest_thread(tx, case["reservation_id"])
        else:
            rows = await tx.all(
                tx.select(messages, messages.c.case_id == case_id).order_by(
                    messages.c.at, messages.c.id
                )
            )
        draft_ids = [r["reply_draft_id"] for r in rows if r["reply_draft_id"]]
        drafts = {
            d["id"]: d
            for d in await tx.all(tx.select(reply_drafts, reply_drafts.c.id.in_(draft_ids or [0])))
        }
    items = [
        {
            "id": m["id"],
            "at": m["at"],
            "direction": m["direction"],
            "sender_type": m["sender_type"],
            "sender_name": m["sender_name"],
            "text": _scrub(services, m["text"]),
            "language": m["language"],
            "category": m["category"],
            "is_automation": m["is_automation"],
            "delivery_status": m["delivery_status"],
            "case_id": m["case_id"],
            "attachments": m["attachments"],
            "reply_draft_id": m["reply_draft_id"],
            "reply_draft": {
                "id": drafts[m["reply_draft_id"]]["id"],
                "status": drafts[m["reply_draft_id"]]["status"],
                "edited": drafts[m["reply_draft_id"]]["edited"],
            }
            if m["reply_draft_id"] in drafts
            else None,
        }
        for m in rows
    ]
    return page(jsonable(items), limit, cursor)


@router.get("/sessions/{session_id}")
async def get_session(session_id: int, services: Svc, _: AdminClaims) -> dict[str, Any]:
    async with services.db.tx() as tx:
        s = await tx.get(agent_sessions, session_id)
    if s is None:
        raise ApiError(404, "not_found", "No such session")
    return jsonable(
        {
            "id": s["id"],
            "subject_type": s["subject_type"],
            "subject_id": s["subject_id"],
            "status": s["status"],
            "summary": _scrub(services, s["summary"]),
            "tokens_total": s["tokens_total"],
            "last_seq": s["last_seq"],
            "updated_at": s["updated_at"],
        }
    )


def _args(raw: dict[str, Any]) -> Any:
    for key in ("args", "arguments"):
        if key in raw:
            return raw[key]
    call = raw.get("tool_call") or raw.get("call") or {}
    return call.get("args") if isinstance(call, dict) else None


@router.get("/sessions/{session_id}/messages")
async def session_messages(
    session_id: int,
    services: Svc,
    _: AdminClaims,
    after_seq: int = 0,
    limit: Limit = 100,
    raw: bool = False,
) -> dict[str, Any]:
    async with services.db.tx() as tx:
        if await tx.get(agent_sessions, session_id) is None:
            raise ApiError(404, "not_found", "No such session")
        rows = await transcript(tx, session_id, after_seq=after_seq, limit=limit)
    items = []
    for r in rows:
        stored = r["raw"] or {}
        args = _args(stored)
        item = {
            "seq": r["seq"],
            "at": r["at"],
            "role": r["role"],
            "text": _scrub(services, r["text"]),
            "tool": r["tool"],
            "args": services.redactor.scrub_json(args)[0] if args is not None else None,
            "verdict": r["verdict"],
            "model": r["model"],
            "tier": r["tier"],
            "tokens_in": r["tokens_in"],
            "tokens_out": r["tokens_out"],
            "event_id": r["event_id"],
            "decision_id": r["decision_id"],
        }
        if raw:
            item["raw"] = services.redactor.scrub_json(stored)[0]
        items.append(item)
    return jsonable(
        {
            "items": items,
            "next_after_seq": rows[-1]["seq"] if len(rows) == limit else None,
            "next_cursor": None,
        }
    )


def _fault_summary(f: Row, n_impacts: int = 0, session_id: int | None = None) -> dict[str, Any]:
    return {
        "id": f["id"],
        "kind": f["kind"],
        "scope": f["scope"],
        "scope_id": f["scope_id"],
        "title": f["title"],
        "symptom": f["symptom"],
        "family": f["family"],
        "status": f["status"],
        "owner_party": f["owner_party"],
        "owner_team": f["owner_team"],
        "eta_at": f["eta_at"],
        "eta_status": f["eta_status"],
        "claimed_eta_at": f["claimed_eta_at"],
        "effective_from": f["effective_from"],
        "effective_to": f["effective_to"],
        "source_ref": f["source_ref"],
        "playbook_id": f["playbook_id"],
        "step": f["step"],
        "lane": f["lane"],
        "rank_band": f["rank_band"],
        "rank_score": f["rank_score"],
        "rank_reasons": list(f["rank_reasons"] or []),
        "impacts": n_impacts,
        "session_id": session_id,
        "created_at": f["created_at"],
        "updated_at": f["updated_at"],
        "closed_at": f["closed_at"],
    }


async def _fault_sessions(tx: Tx, ids: list[int]) -> dict[int, int]:
    rows = await tx.all(
        tx.select(
            agent_sessions,
            agent_sessions.c.subject_type == "fault",
            agent_sessions.c.subject_id.in_(ids or [0]),
        )
    )
    return {r["subject_id"]: r["id"] for r in rows}


@router.get("/faults")
async def list_faults(
    services: Svc,
    _: AdminClaims,
    status: str | None = None,
    scope_id: str | None = None,
    limit: Limit = 50,
    cursor: str | None = None,
) -> dict[str, Any]:
    async with services.db.tx() as tx:
        stmt = tx.select(faults)
        if status:
            stmt = stmt.where(faults.c.status == status)
        if scope_id:
            stmt = stmt.where(faults.c.scope_id == scope_id)
        rows = await tx.all(
            stmt.order_by(faults.c.rank_band.asc(), faults.c.rank_score.desc(), faults.c.id.asc())
        )
        ids = [r["id"] for r in rows]
        counts = {
            r["fault_id"]: r["n"]
            for r in await tx.all(
                sa.select(impacts.c.fault_id, sa.func.count().label("n"))
                .where(impacts.c.organisation_id == tx.org, impacts.c.fault_id.in_(ids or [0]))
                .group_by(impacts.c.fault_id)
            )
        }
        sessions = await _fault_sessions(tx, ids)
    items = [_fault_summary(f, counts.get(f["id"], 0), sessions.get(f["id"])) for f in rows]
    return page(jsonable(items), limit, cursor)


@router.get("/faults/{fault_id}")
async def get_fault(fault_id: int, services: Svc, _: AdminClaims) -> dict[str, Any]:
    async with services.db.tx() as tx:
        f = await tx.get(faults, fault_id)
        if f is None:
            raise ApiError(404, "not_found", "No such fault")
        imps = await tx.all(
            tx.select(impacts, impacts.c.fault_id == fault_id).order_by(impacts.c.id)
        )
        rsvs = {
            r["resource_id"]: r
            for r in await tx.all(
                tx.select(
                    reservations,
                    reservations.c.resource_id.in_([i["reservation_id"] for i in imps] or [""]),
                )
            )
        }
        linked = await tx.scalars(
            tx.select_cols(ticket_links, ticket_links.c.ticket_id).where(
                ticket_links.c.subject_type == "fault", ticket_links.c.subject_id == fault_id
            )
        )
        tks = await tx.all(
            tx.select(
                tickets,
                sa.or_(tickets.c.fault_id == fault_id, tickets.c.id.in_(list(linked) or [0])),
            ).order_by(tickets.c.id)
        )
        sessions = await _fault_sessions(tx, [fault_id])
    body = _fault_summary(f, len(imps), sessions.get(fault_id))
    body["impacts"] = [
        {
            "id": i["id"],
            "reservation_id": i["reservation_id"],
            "case_id": i["case_id"],
            "guest_name": rsvs[i["reservation_id"]]["guest_name"]
            if i["reservation_id"] in rsvs
            else None,
            "arrival": rsvs[i["reservation_id"]]["arrival_date"]
            if i["reservation_id"] in rsvs
            else None,
            "departure": rsvs[i["reservation_id"]]["departure_date"]
            if i["reservation_id"] in rsvs
            else None,
            "state": i["state"],
            "last_told_eta": i["last_told_eta"],
        }
        for i in imps
    ]
    body["tickets"] = [_ticket(t) for t in tks]
    return jsonable(body)


@router.get("/decisions/{decision_id}")
async def get_decision(decision_id: int, services: Svc, _: AdminClaims) -> dict[str, Any]:
    async with services.db.tx() as tx:
        d = await tx.get(decisions, decision_id)
    if d is None:
        raise ApiError(404, "not_found", "No such decision")
    body = {k: d[k] for k in d.keys() if k != "organisation_id"}
    body["args"] = services.redactor.scrub_json(d["args"])[0] if d["args"] else d["args"]
    body["result"] = services.redactor.scrub_json(d["result"])[0] if d["result"] else d["result"]
    return jsonable(body)


# ----------------------------------------------------------------------------- takeover


@router.post("/cases/{case_id}/takeover")
async def takeover(
    case_id: int, services: Svc, claims: AdminClaims, body: TakeoverBody | None = None
) -> dict[str, Any]:
    body = body or TakeoverBody()
    now = services.now()
    async with services.db.tx() as tx:
        case = await _case(tx, case_id)
        held_by = case["behind_person"]
        if case["mode"] == "person" and held_by and held_by != claims.sub and not body.force:
            raise ApiError(
                409,
                "held_by_colleague",
                f"{case['behind_person_name'] or held_by} is handling this case",
                {"behind_person": case["behind_person_name"] or held_by},
            )
        await require_permission(
            services, claims, "case:takeover", resource={"case_id": case_id}, context={}
        )
        row = await tx.set(
            cases,
            case_id,
            mode="person",
            behind_person=claims.sub,
            behind_person_name=claims.name or claims.sub,
            behind_team=claims.team,
            taken_over_at=now,
            updated_at=now,
        )
        assert row is not None
        session = await ensure(tx, "case", case_id)
        who = claims.name or claims.sub
        text = f"{who} took over the conversation" + (f": {body.reason}" if body.reason else "")
        if held_by and held_by != claims.sub and case["mode"] == "person":
            text += f" (from {case['behind_person_name'] or held_by})"
        await append(
            services,
            session["id"],
            "staff",
            text=_scrub(services, text),
            raw={"action": "takeover", "by": claims.sub, "name": who, "reason": body.reason},
            tx=tx,
        )
    services.bus.publish(
        "case.taken_over", case_id, f"{who} took over", now, Audience(), case_id=case_id, by=who
    )
    item_ids = await assist_turn(services, case_id, [])
    return jsonable({"case": _case_head(row), "assist_item_ids": item_ids})


@router.post("/cases/{case_id}/release")
async def release(
    case_id: int, services: Svc, claims: AdminClaims, body: ReleaseBody | None = None
) -> dict[str, Any]:
    body = body or ReleaseBody()
    now = services.now()
    who = claims.name or claims.sub
    async with services.db.tx() as tx:
        case = await _case(tx, case_id)
        if case["mode"] != "person":
            raise ApiError(409, "not_taken_over", "The agent is already in charge of this case")
        await require_permission(
            services, claims, "case:takeover", resource={"case_id": case_id}, context={}
        )
        row = await tx.set(cases, case_id, mode="agent", updated_at=now)
        assert row is not None
        await tx.execute(
            tx.update(
                assist_items,
                assist_items.c.case_id == case_id,
                assist_items.c.dismissed_at.is_(None),
            ).values(dismissed_at=now, dismiss_reason="released")
        )
        note = _scrub(services, body.note.strip()) or ""
        session = await ensure(tx, "case", case_id)
        seq = await append(
            services,
            session["id"],
            "staff",
            text=f"{who} handed the conversation back" + (f": {note}" if note else ""),
            raw={"action": "release", "by": claims.sub, "name": who, "note": note},
            tx=tx,
        )
        event_id, _ = await enqueue(
            tx,
            services,
            internal(
                "staff_message",
                now,
                {"case_id": case_id, "note": True},
                note or f"{who} handed the conversation back",
                dedupe=f"release:{case_id}:{seq}",
            ),
        )
    services.bus.publish(
        "case.released", case_id, f"{who} handed back", now, Audience(), case_id=case_id, by=who
    )
    return jsonable({"case": _case_head(row), "event_id": event_id})


async def _suggestion(tx: Tx, case_id: int, item_id: int | None) -> tuple[Row | None, Row | None]:
    if not item_id:
        return None, None
    item = await tx.get(assist_items, item_id)
    if item is None or item["case_id"] != case_id or item["kind"] != "suggested_reply":
        raise ApiError(404, "not_found", "No such suggestion on this case")
    draft_id = (item["body"] or {}).get("draft_id")
    draft = await tx.get(reply_drafts, draft_id) if draft_id else None
    return item, draft


@router.post("/cases/{case_id}/messages")
async def staff_message(
    case_id: int,
    body: StaffMessageBody,
    services: Svc,
    claims: AdminClaims,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> dict[str, Any]:
    now = services.now()
    text = body.text.strip()
    who = claims.name or claims.sub
    async with services.db.tx() as tx:
        case = await _case(tx, case_id)
        idem = f"staffmsg:{case_id}:{idempotency_key or uuid.uuid4().hex}"
        repeat = await tx.first(tx.select(messages, messages.c.idem_key == idem))
        if repeat:
            return {"status": "sent", "message_id": repeat["id"], "duplicate": True}
        await require_permission(
            services,
            claims,
            "reply:send",
            resource={"case_id": case_id},
            context={"audience": "guest", "actor_team": claims.team},
        )
        known = await known_values(tx, services.vault)
        if credential_in_text(text, known):
            raise ApiError(
                409,
                "credential_in_text",
                "A credential value is in the text. Send the code through the guest's door-code "
                "screen; this cannot be acknowledged.",
            )
        item, draft = await _suggestion(tx, case_id, body.from_suggestion_id)
        ctx = await tips.load_context(tx, services, case)
        promised = promised_times(text, now)
        brief = tips.staff_brief(
            ctx, draft["brief"] if draft else None, extra_values=[due for _, due in promised]
        )
        if case["reservation_id"]:
            conv = await conversation_for(tx, reservation_id=case["reservation_id"])
        else:
            conv = await conversation_for(
                tx,
                reservation_id=None,
                counterpart_type=case["sender_type"],
                counterpart_ref=case["sender_ref"] or str(case_id),
            )
        checks = code_checks(
            text, brief, known_values=known, previous_texts=await previous_texts(tx, conv)
        )
        if failed(checks) and not body.acknowledge_warnings:
            raise ApiError(
                409,
                "checks_failed",
                "Some checks failed; resend with acknowledge_warnings to send anyway",
                {"checks": checks},
            )
        msg = await send_outbound(
            tx,
            services,
            conversation=conv,
            text=text,
            sender_type="staff",
            sender_name=who,
            source="admin",
            at=now,
            language=ctx.language,
            case_id=case_id,
            category="reply",
            reply_draft_id=draft["id"] if draft else None,
            idem_key=idem,
        )
        message_id = int(msg["id"])
        await tx.execute(
            tx.update(cases, cases.c.id == case_id).values(
                staff_actions=cases.c.staff_actions + 1, updated_at=now
            )
        )
        suggested = (item["body"] or {}).get("text") if item else None
        edited = suggested is not None and text != suggested.strip()
        if item:
            await tx.set(assist_items, item["id"], used_at=now)
        if draft and draft["status"] != "sent":
            await tx.set(
                reply_drafts,
                draft["id"],
                status="sent",
                final=text,
                edited=edited,
                sent_by=claims.sub,
                message_id=message_id,
                sent_at=now,
            )
        if edited:
            situation = ctx.open_needs[0]["situation_type"] if ctx.open_needs else None
            await tx.insert(
                style_examples,
                {
                    "language": ctx.language,
                    "situation_type": situation,
                    "text": text,
                    "source": "staff_edit",
                },
            )
        promise_ids = []
        for sentence, due in promised:
            row = await tx.insert(
                promises,
                {
                    "case_id": case_id,
                    "reservation_id": case["reservation_id"],
                    "to_whom": "guest",
                    "text": sentence,
                    "due_at": due,
                    "made_by": claims.sub,
                    "source_ref": f"message:{message_id}",
                    "status": "open",
                },
            )
            promise_ids.append(row["id"])
        next_due = min((due for _, due in promised), default=None)
        await note_reply(tx, services, case_id, now, next_due)
        event_id, _ = await enqueue(
            tx,
            services,
            internal(
                "staff_message",
                now,
                {"case_id": case_id, "message_id": message_id},
                text,
                dedupe=f"staffmsg:{message_id}",
            ),
        )
        log_reply(
            services,
            case_id=case_id,
            draft_id=draft["id"] if draft else 0,
            audience="guest",
            language=ctx.language,
            critic_score=((draft["critic"] or {}).get("score") if draft else 0) or 0,
            checks=checks,
            staff_edited=edited or draft is None,
            sent_by="staff",
        )
    return {
        "status": "sent",
        "message_id": message_id,
        "event_id": event_id,
        "promise_ids": promise_ids,
        "edited": edited,
        "checks": checks,
    }


@router.post("/cases/{case_id}/notes")
async def add_note(
    case_id: int, body: NoteBody, services: Svc, claims: AdminClaims
) -> dict[str, Any]:
    who = claims.name or claims.sub
    async with services.db.tx() as tx:
        await _case(tx, case_id)
        session = await ensure(tx, "case", case_id)
        seq = await append(
            services,
            session["id"],
            "staff",
            text=_scrub(services, body.text.strip()),
            raw={"action": "note", "by": claims.sub, "name": who},
            tx=tx,
        )
    return {"status": "noted", "session_id": session["id"], "seq": seq}


# ----------------------------------------------------------------------------- assist


@router.get("/cases/{case_id}/assist")
async def get_assist(case_id: int, services: Svc, _: AdminClaims) -> dict[str, Any]:
    async with services.db.tx() as tx:
        case = await _case(tx, case_id)
        items = await current_items(tx, case_id)
    if case["mode"] == "person" and items["next_action"] is None:
        await assist_turn(services, case_id, [])
        async with services.db.tx() as tx:
            items = await current_items(tx, case_id)
    return jsonable({"case_id": case_id, "mode": case["mode"], **items})


@router.post("/cases/{case_id}/assist/ask")
async def ask(case_id: int, body: AskBody, services: Svc, _: AdminClaims) -> dict[str, Any]:
    async with services.db.tx() as tx:
        await _case(tx, case_id)
    return jsonable(await answer_question(services, case_id, body.question))


@router.post("/cases/{case_id}/assist/{item_id}/dismiss")
async def dismiss(
    case_id: int,
    item_id: int,
    services: Svc,
    claims: AdminClaims,
    body: DismissBody | None = None,
) -> dict[str, Any]:
    body = body or DismissBody()
    now = services.now()
    async with services.db.tx() as tx:
        item = await tx.get(assist_items, item_id)
        if item is None or item["case_id"] != case_id:
            raise ApiError(404, "not_found", "No such assist item on this case")
        reason = (body.reason or "").strip() or "dismissed"
        await tx.set(assist_items, item_id, dismissed_at=now, dismiss_reason=reason)
        await tx.insert(
            feedback,
            {
                "case_id": case_id,
                "from_type": "staff",
                "from_sub": claims.sub,
                "reason": "assist_item_dismissed",
                "note": f"{item['kind']}: {reason}",
                "effects": [{"assist_item_id": item_id, "kind": item["kind"]}],
                "at": now,
            },
        )
    services.bus.publish(
        "assist.updated", case_id, f"{item['kind']} dismissed", now, Audience(), case_id=case_id
    )
    return {"status": "dismissed", "id": item_id}


@router.post("/cases/{case_id}/assist/{item_id}/run")
async def run_proposed_action(
    case_id: int,
    item_id: int,
    services: Svc,
    claims: AdminClaims,
) -> dict[str, Any]:
    """Run a proposed-action card through the gate as the caller (plan sections 20 & 24.7)."""
    from app.gate import gate
    from app.tools.registry import ToolCtx, ToolError, registry

    now = services.now()
    async with services.db.tx() as tx:
        case = await _case(tx, case_id)
        item = await tx.first(
            tx.select(assist_items, assist_items.c.id == item_id).with_for_update()
        )
        if item is None or item["case_id"] != case_id or item["kind"] != "proposed_action":
            raise ApiError(404, "not_found", "No such proposed action on this case")
        if item["dismissed_at"] is not None or item["used_at"] is not None:
            raise ApiError(409, "stale_action", "This proposed action was already run or dismissed")
        body = dict(item["body"] or {})
        tool_name = body.get("tool")
        raw_args = dict(body.get("args") or {})
        if not tool_name:
            raise ApiError(409, "stale_action", "Proposed action has no tool")
        # Check freshness before running.
        stale = await gate.check_resume_freshness(
            tx, services, tool_name, raw_args, {"reservation_id": case["reservation_id"]}
        )
        if stale:
            await tx.set(assist_items, item_id, dismissed_at=now, dismiss_reason=f"stale: {stale}")
            raise ApiError(409, "stale_action", stale)
        session = await ensure(tx, "case", case_id)
    try:
        tool = registry.get(tool_name)
        args = registry.validate(tool_name, raw_args)
    except ToolError as exc:
        raise ApiError(409, "stale_action", str(exc)) from exc

    ctx = ToolCtx(
        services=services,
        session=session,
        case=case,
        mode="agent",  # caller explicitly runs the action as themselves
        actor=claims.actor(),
    )
    verdict = await gate.submit(ctx, tool, args, idem=f"assist_run:{case_id}:{item_id}")
    async with services.db.tx() as tx:
        await tx.set(assist_items, item_id, used_at=now)
        await tx.execute(
            tx.update(cases, cases.c.id == case_id).values(
                staff_actions=cases.c.staff_actions + 1, updated_at=now
            )
        )
    services.bus.publish(
        "assist.updated",
        case_id,
        f"ran proposed action {tool_name}",
        now,
        Audience(),
        case_id=case_id,
    )
    return jsonable({"item_id": item_id, "tool": tool_name, **verdict.as_tool_result()})
