"""Routing: identify, split, attach, prioritise, then hand to sessions.

Events without references are resolved in this order: the ``by`` field against vendors,
workers, staff and guests; that party's open tickets and today's jobs; unit and
building names in the text. What still matches nothing goes to the unlinked list on
the admin board instead of being dropped.
"""

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

import sqlalchemy as sa

from app.agent.session import ensure as ensure_session
from app.cases import service as case_service
from app.db.models import (
    OPEN_TICKET_STATUSES,
    agent_sessions,
    cases,
    events,
    faults,
    impacts,
    messages,
    needs,
    people,
    reservations,
    tickets,
    units,
    vendor_workers,
    vendors,
)
from app.db.session import Row, Tx
from app.events.stream import Audience
from app.faults import service as fault_service
from app.ingest.goal_keys import thing_of
from app.messages.store import add_inbound, conversation_for, publish_delivery_update
from app.operating_lessons.identity import CLASSIFICATION_REQUIRED, may_need_classification
from app.operating_lessons.routing import LOCK_WORK, open_handover, property_work_keys
from app.playbooks import store as playbook_store
from app.routing.leak import ACTIVE_LEAK, active_leak_excerpt, dispatch_assessment
from app.routing.places import PlaceIndex
from app.routing.safety import apply_guest_safety
from app.routing.split import NeedDraft, is_followup, read_message
from app.tickets.proof import jobs_for_need
from app.tickets.service import add_update
from app.timeutil import DEFAULT_ZONE as BERLIN

LIVE = ("booked", "confirmed", "pre_checkin", "during_stay")


@dataclass
class Target:
    session_id: int
    mode: str = "agent"
    note: str | None = None
    observations: dict[str, Any] = field(default_factory=dict)
    confidence: float = 1.0
    # The needs this event opened or joined: the turn works on these first.
    need_ids: list[int] = field(default_factory=list)


@dataclass
class Routed:
    targets: list[Target] = field(default_factory=list)
    unlinked: bool = False

    def add(
        self,
        session_id: int,
        mode: str = "agent",
        note: str | None = None,
        *,
        observations: dict[str, Any] | None = None,
        confidence: float = 1.0,
        need_ids: list[int] | None = None,
    ) -> None:
        if not any(t.session_id == session_id for t in self.targets):
            self.targets.append(
                Target(
                    session_id,
                    mode,
                    note,
                    dict(observations or {}),
                    confidence,
                    list(need_ids or []),
                )
            )


def _ref(ev: Row, *keys: str) -> Any:
    refs = ev["refs"] or {}
    for k in keys:
        if refs.get(k) not in (None, "", []):
            return refs[k]
    return None


async def _case_target(
    tx: Tx,
    routed: Routed,
    case: Row,
    note: str | None = None,
    *,
    observations: dict[str, Any] | None = None,
    confidence: float = 1.0,
    need_ids: list[int] | None = None,
) -> None:
    s = await ensure_session(tx, "case", case["id"])
    routed.add(
        s["id"],
        "assist" if case["mode"] == "person" else "agent",
        note,
        observations=observations,
        confidence=confidence,
        need_ids=need_ids,
    )


async def _fault_target(tx: Tx, routed: Routed, fault_id: int, note: str | None = None) -> None:
    s = await ensure_session(tx, "fault", fault_id)
    routed.add(s["id"], "agent", note)


async def _set_event(tx: Tx, ev: Row, **values: Any) -> None:
    await tx.execute(tx.update(events, events.c.id == ev["id"]).values(**values))


async def route(services: Any, batch: list[Row]) -> Routed:
    ev = batch[0]
    routed = Routed()
    async with services.db.tx() as tx:
        handler = ROUTES.get(ev["kind"], _route_unlinked)
        await handler(tx, services, batch, routed)
        if routed.targets:
            case_ids = []
            for t in routed.targets:
                s = await tx.get(agent_sessions, t.session_id)
                if s and s["subject_type"] == "case":
                    case_ids.append(s["subject_id"])
            if case_ids:
                await _set_event(tx, ev, case_ids=case_ids)
    return routed


# --------------------------------------------------------------------------- guests


async def _live_stay_by_name(tx: Tx, now: datetime, text: str) -> Row | None:
    today = now.astimezone(BERLIN).date()
    rows = await tx.all(
        tx.select(
            reservations,
            reservations.c.lifecycle_state.in_(LIVE),
            reservations.c.arrival_date <= today + timedelta(days=1),
            reservations.c.departure_date >= today,
        )
    )
    low = text.lower()
    hits = [
        r
        for r in rows
        if r["guest_first_name"]
        and re.search(r"\b" + re.escape(r["guest_first_name"].lower()) + r"\b", low)
    ]
    return hits[0] if len(hits) == 1 else None


async def attach_needs(
    tx: Tx,
    services: Any,
    case: Row,
    drafts: list[NeedDraft],
    ev: Row,
    *,
    language: str | None = None,
    source_events: list[Row] | None = None,
    keep_missed_reports: bool = False,
) -> list[Row]:
    """A second report of the same situation joins the existing need."""
    from app.planning.service import publish_change

    out: list[Row] = []
    unit = await tx.get(units, case["unit_id"]) if case["unit_id"] else None
    has_open = await tx.count(needs, needs.c.case_id == case["id"], needs.c.status == "open")
    real = [d for d in drafts if d.situation_type != "default_unknown" or d.assignment_identity]
    selected = []
    for draft in real if has_open or real else drafts:
        report = draft.assignment_identity
        excerpt = str(
            report["source_excerpt"] if report else draft.reported_excerpt or draft.summary
        )
        source = next(
            (
                event
                for event in source_events or ()
                if excerpt.casefold() in (event["text"] or "").casefold()
            ),
            ev,
        )
        selected.append((draft, source, False))
    if keep_missed_reports and (has_open or real):
        addressed = {source["id"] for _, source, _ in selected}
        for event in source_events or ():
            source_text = event["text"] or ""
            if (
                event["id"] not in addressed
                and not is_followup(source_text.lower(), standalone=True)
                and may_need_classification(source_text)
            ):
                selected.append((NeedDraft(source_text[:200], "default_unknown"), event, True))
    for d, source, manual_review in selected:
        if (
            d.situation_type == "building_outage"
            and unit is not None
            and not _building_heating(unit)
        ):
            # This flat has its own boiler: a cold flat is a repair, not a building outage.
            d = NeedDraft(
                summary=d.summary,
                situation_type="something_broken",
                flags=d.flags,
                thing="boiler",
                matched=d.matched,
            )
        identity = d.assignment_identity
        status = CLASSIFICATION_REQUIRED if manual_review else "open"
        query = tx.select(needs, needs.c.case_id == case["id"])
        if manual_review:
            query = query.where(needs.c.source_event_id == source["id"])
        else:
            query = query.where(needs.c.status == status)
            if identity:
                query = query.where(
                    needs.c.assignment_identity["work_type"].astext == identity["work_type"]
                )
            else:
                query = query.where(needs.c.situation_type == d.situation_type)
                if d.thing and d.situation_type == "something_broken":
                    query = query.where(needs.c.hypothesis == d.thing)
        existing = await tx.first(query)
        if existing is None and identity and d.thing and d.situation_type == "something_broken":
            # A repeat report can acquire an identity after the specialist workflow already started.
            existing = await tx.first(
                tx.select(
                    needs,
                    needs.c.case_id == case["id"],
                    needs.c.status == "open",
                    needs.c.situation_type == d.situation_type,
                    needs.c.hypothesis == d.thing,
                    needs.c.assignment_identity["work_type"].astext.is_(None),
                ).order_by(needs.c.id)
            )
        if existing:
            merged = sorted(set(existing["flags"] or []) | set(d.flags))
            existing = await tx.set(needs, existing["id"], flags=merged)
            out.append(existing)
            continue
        got = await playbook_store.active(tx, d.situation_type) or await playbook_store.active(
            tx, "default_unknown"
        )
        version_row, body = got  # type: ignore[misc]
        from app.rules import store as rule_store

        seq = await rule_store.current_seq(tx)
        first_step_id = body.steps[0].step_id(0) if body.steps else "step_0"
        initial_lane = "open" if body.id == "default_unknown" else "constrained"
        need = await tx.insert(
            needs,
            {
                "case_id": case["id"],
                "summary": d.summary,
                "situation_type": body.id,
                "flags": d.flags,
                "playbook_id": body.id,
                "playbook_version_id": version_row["id"],
                "ruleset_seq": seq,
                "step_id": first_step_id,
                "lane": initial_lane,
                "proof": body.proof.model_dump(exclude_none=True),
                "hypothesis": d.thing,
                "assignment_identity": identity,
                "source_event_id": source["id"],
                "status": status,
                "waiting_on": "assignment_classification" if manual_review else None,
                "created_at": services.now(),
            },
        )
        await playbook_store.count(tx, version_row["id"], "uses")
        out.append(need)
        if manual_review:
            tx.after_commit(lambda: publish_change(services, [case["unit_id"]]))
        services.bus.publish(
            "need.updated",
            need["id"],
            f"new need: {d.summary[:80]}",
            services.now(),
            Audience(),
            case_id=case["id"],
        )
    # Fault matching: a need about the building's heating or a known flat fault joins it.
    if case["unit_id"]:
        unit = await tx.get(units, case["unit_id"])
        scope = (
            [s for s in (case["unit_id"], unit["building_id"], unit["property_id"]) if s]
            if unit
            else []
        )
        open_faults = await tx.all(
            tx.select(faults, faults.c.status == "open", faults.c.scope_id.in_(scope))
        )
        for need in out:
            for f in open_faults:
                if _fault_matches(f, need):
                    await tx.set(needs, need["id"], fault_id=f["id"])
                    await fault_service.add_impact(
                        tx, f["id"], case["reservation_id"], case["id"], "confirmed"
                    )
                    await tx.execute(
                        tx.update(
                            impacts,
                            impacts.c.fault_id == f["id"],
                            impacts.c.reservation_id == case["reservation_id"],
                        ).values(state="confirmed", case_id=case["id"])
                    )
    return out


def _building_heating(unit: Row) -> bool:
    tech = (unit["raw"].get("profile") or {}).get("technical") or {}
    text = f"{tech.get('heating') or ''} {tech.get('boiler') or ''}".lower()
    return "of the building" in text or "central" in text or "district" in text


def _fault_matches(fault: Row, need: Row) -> bool:
    family = fault["family"] or ""
    thing = need["hypothesis"] or ""
    if need["situation_type"] in ("building_outage",) and family in (
        "heating",
        "hot_water",
        "boiler",
        "building_heating",
    ):
        return True
    if (
        need["situation_type"] in ("something_broken", "building_outage")
        and thing
        and thing == family
    ):
        return True
    if need["situation_type"] == "cannot_get_in" and family in ("lock_battery", "door"):
        return True
    if need["situation_type"] == "planned_change" and fault["kind"] == "access_change":
        return True
    return False


def priority_for(flags: list[str], drafts: list[NeedDraft], phase: str) -> str:
    if {"danger", "health"} & set(flags) or {"no_access", "nowhere_to_sleep"} & set(flags):
        return "critical"
    if any(d.situation_type == "cannot_get_in" for d in drafts):
        return "critical"
    if phase == "during_stay" and any(d.thing == ACTIVE_LEAK for d in drafts):
        return "urgent"
    return phase


async def _route_guest_message(tx: Tx, services: Any, batch: list[Row], routed: Routed) -> None:
    ev = batch[0]
    rid = _ref(ev, "reservationResourceId", "reservation_id")
    now = services.now()
    text = "\n".join(b["text"] or "" for b in batch)
    rsv = await tx.get(reservations, rid) if rid else None
    if rsv is None:
        rsv = await _live_stay_by_name(tx, now, text)
    if rsv is None:
        sender = (
            ev["by_name"]
            if ev["by_name"] not in (None, "guest")
            else (ev["refs"] or {}).get("sender_ref")
        )
        if not sender:
            routed.unlinked = True
            return
        case, _ = await case_service.ensure_case(
            tx, services, reservation_id=None, sender_ref=str(sender), sender_type="unknown"
        )
    else:
        message_id = _ref(ev, "message_id")
        inbound = await tx.get(messages, message_id) if message_id else None
        case = await tx.get(cases, inbound["case_id"]) if inbound and inbound["case_id"] else None
        if not case or case["status"] != "open" or case["reservation_id"] != rsv["resource_id"]:
            case, _ = await case_service.ensure_case(
                tx, services, reservation_id=rsv["resource_id"]
            )
    conv = await conversation_for(
        tx, reservation_id=case["reservation_id"], counterpart_ref=case["sender_ref"]
    )
    for b in batch:
        if (b["refs"] or {}).get("message_id"):
            await tx.execute(
                tx.update(messages, messages.c.id == b["refs"]["message_id"]).values(
                    case_id=case["id"]
                )
            )
            continue
        await add_inbound(
            tx,
            services,
            conversation=conv,
            at=b["at"],
            text=b["text"] or "",
            sender_type="guest",
            sender_name=rsv["guest_name"] if rsv else ev["by_name"],
            source=b["source"],
            attachments=b["attachments"],
            case_id=case["id"],
            idem_key=f"event:{b['id']}",
        )
    bodies = await playbook_store.bodies(tx)
    all_attachments = [a for b in batch for a in (b["attachments"] or [])]
    unit = await tx.get(units, case["unit_id"]) if rsv and case["unit_id"] else None
    property_id = unit["property_id"] if unit else None
    assignment_keys = await property_work_keys(tx, property_id, text) if property_id else None
    outcome = await read_message(
        services, text, bodies, attachments=all_attachments, assignment_keys=assignment_keys
    )
    drafts, language, flags, observations = (
        outcome.drafts,
        outcome.language,
        outcome.flags,
        outcome.observations,
    )
    if (
        is_followup(text.lower(), standalone=True)
        and drafts
        and all(d.situation_type == "default_unknown" and not d.assignment_identity for d in drafts)
    ):
        drafts = []  # "Any news?" joins the open needs; it does not open a new one
    attached = await attach_needs(
        tx,
        services,
        case,
        drafts,
        ev,
        language=language,
        source_events=batch,
        keep_missed_reports=bool(
            property_id
            and not {"danger", "health", "legal", "money"}.intersection(
                [*flags, *(case["flags"] or [])]
            )
            and observations.get("guest.says_fixed") is not True
            and not is_followup(text.lower(), standalone=True)
        ),
    )
    if observations.get("guest.says_fixed") is False:
        reported_locks = {draft.thing for draft in drafts if draft.thing in LOCK_WORK}
        reported_assignments = {
            d.assignment_identity["work_type"] for d in drafts if d.assignment_identity
        }
        if reported_locks or reported_assignments:
            reported_needs = await tx.all(
                tx.select(
                    needs,
                    needs.c.case_id == case["id"],
                    sa.or_(
                        needs.c.hypothesis.in_(reported_locks),
                        needs.c.assignment_identity["work_type"].astext.in_(reported_assignments),
                    ),
                )
                .order_by(needs.c.id)
                .with_for_update()
            )
            for need in reported_needs:
                await _reopen_after_feedback(tx, services, case, need, ev)
        reported_item = thing_of(text)
        matched = await tx.all(
            tx.select(
                needs,
                needs.c.case_id == case["id"],
                needs.c.status == "open",
                needs.c.situation_type == "something_broken",
                needs.c.proof_seen.has_key("vendor_done_proven"),
            ).with_for_update()
        )
        if reported_item:
            matched = [need for need in matched if need["hypothesis"] == reported_item]
        if len(matched) == 1:
            await _reopen_after_feedback(tx, services, case, matched[0], ev)
    phase = case_service.stay_phase(rsv, now)
    prio = priority_for(flags, drafts, phase)
    case = await case_service.set_priority(tx, case, prio)
    case = await case_service.note_guest_message(tx, services, case, ev["at"], prio)
    values: dict[str, Any] = {
        "flags": sorted(set(case["flags"] or []) | set(flags)),
        "updated_at": now,
    }
    from app.routing.split import language_of

    # An explicit "please answer in X" wins over the language the guest writes in.
    written = outcome.reply_language or language_of(text, default="") or (language or "")
    if written:
        values["language"] = written  # reply in the language the guest writes in
    if "legal" in flags and case["mode"] == "agent" and "danger" not in flags:
        values["flags"] = sorted(set(values["flags"]) | {"person_leads"})
    case = await tx.set(cases, case["id"], **values)
    case = await apply_guest_safety(
        tx, services, case, ev, text, flags, batch_event_ids=tuple(item["id"] for item in batch)
    )
    if (
        property_id
        and case["mode"] == "agent"
        and phase != "after_stay"
        and not {"danger", "health", "person_leads"} & set(case["flags"] or [])
    ):
        for need in attached:
            if need["assignment_identity"]:
                await open_handover(tx, services, case, need)
            if (
                need["status"] == "open"
                and need["hypothesis"] == ACTIVE_LEAK
                and rid
                and ev["sender_type"] == "guest"
                and active_leak_excerpt(text)
                and observations.get("guest.says_fixed") is not True
                and observations.get("guest.asks_for_person") is not True
            ):
                await dispatch_assessment(tx, services, case, need, ev)
    if "danger" not in flags:
        # Step 5: Rank the case and its linked tickets and faults.
        from app.ranking.score import rank_linked

        await rank_linked(tx, services, case_id=case["id"], observations=observations)
        case = await tx.get(cases, case["id"]) or case
    services.bus.publish("case.updated", case["id"], "guest wrote", now, Audience())
    await _case_target(
        tx,
        routed,
        case,
        observations=observations,
        confidence=outcome.min_confidence,
        need_ids=[n["id"] for n in attached if n["status"] == "open"],
    )


async def _route_voice_turn(tx: Tx, services: Any, batch: list[Row], routed: Routed) -> None:
    await _route_guest_message(tx, services, batch, routed)


# --------------------------------------------------------------------------- internal kinds


async def _route_ticket_update(tx: Tx, services: Any, batch: list[Row], routed: Routed) -> None:
    for ev in batch:
        for cid in _ref(ev, "case_ids") or []:
            case = await tx.get(cases, cid)
            if case and case["status"] == "open":
                await _case_target(tx, routed, case)
        for fid in _ref(ev, "fault_ids") or []:
            await _fault_target(tx, routed, fid)


FAULT_NEEDS = {
    "heating": "building_outage",
    "access": "planned_change",
    "internet": "something_broken",
    "outside": "something_broken",
}


async def _route_fault_update(tx: Tx, services: Any, batch: list[Row], routed: Routed) -> None:
    for ev in batch:
        cid = _ref(ev, "case_id")
        case = await tx.get(cases, cid) if cid else None
        if not case or case["status"] != "open":
            continue
        fault = await tx.get(faults, _ref(ev, "fault_id"))
        situation = FAULT_NEEDS.get(fault["family"] or "") if fault else None
        if situation and fault["status"] == "open":
            linked = await tx.first(
                tx.select(needs, needs.c.case_id == case["id"], needs.c.fault_id == fault["id"])
            )
            if not linked:
                drafts = [
                    NeedDraft(
                        summary=fault["title"] or fault["symptom"],
                        situation_type=situation,
                        thing=fault["family"],
                    )
                ]
                for need in await attach_needs(tx, services, case, drafts, ev):
                    await tx.set(needs, need["id"], fault_id=fault["id"])
        await _case_target(tx, routed, case)


async def _route_session(tx: Tx, services: Any, batch: list[Row], routed: Routed) -> None:
    for ev in batch:
        sid = _ref(ev, "session_id")
        if sid:
            s = await tx.get(agent_sessions, sid)
            if s and s["subject_type"] == "case":
                case = await tx.get(cases, s["subject_id"])
                if case and case["status"] == "open":
                    await _case_target(tx, routed, case)
                continue
            if s:
                routed.add(s["id"])
                continue
        cid = _ref(ev, "case_id")
        if cid:
            case = await tx.get(cases, cid)
            if case and case["status"] == "open":
                await _case_target(tx, routed, case)
        fid = _ref(ev, "fault_id")
        if fid:
            await _fault_target(tx, routed, fid)


async def _route_feedback(tx: Tx, services: Any, batch: list[Row], routed: Routed) -> None:
    for ev in batch:
        cid = _ref(ev, "case_id")
        if not cid and _ref(ev, "need_id"):
            need = await tx.get(needs, _ref(ev, "need_id"))
            cid = need["case_id"] if need else None
        case = await tx.get(cases, cid) if cid else None
        if case is None:
            continue
        if (ev["refs"] or {}).get("solved") is False:
            need = await tx.first(
                tx.select(
                    needs, needs.c.id == _ref(ev, "need_id"), needs.c.case_id == case["id"]
                ).with_for_update()
            )
            if need:
                await _reopen_after_feedback(tx, services, case, need, ev)
        await _case_target(tx, routed, case)


async def _reopen_after_feedback(tx: Tx, services: Any, case: Row, need: Row, ev: Row) -> None:
    repair = need["situation_type"] == "something_broken"
    evidence = need["proof_seen"] or []
    assignment_reopened = False
    if need["hypothesis"] in LOCK_WORK or need["assignment_identity"]:
        from app.operating_lessons.review import reopen_source

        assignment_reopened = await reopen_source(tx, services, need, ev)
    if need["status"] == "open" and not (
        assignment_reopened or (repair and "vendor_done_proven" in evidence)
    ):
        return
    if repair and (not assignment_reopened or "vendor_done_proven" in evidence):
        for job in await jobs_for_need(tx, need):
            await add_update(
                tx,
                job["id"],
                by="engine",
                kind="repair_reopened",
                body={"need_id": need["id"], "event_id": ev["id"]},
                at=services.now(),
            )
        evidence = []
    await tx.set(
        needs,
        need["id"],
        status="open",
        reopened=need["reopened"] + 1,
        proof_seen=evidence,
        closed_at=None,
        waiting_on=None,
    )
    await playbook_store.count(tx, need["playbook_version_id"], "corrections")
    if case["status"] == "closed":
        await tx.set(cases, case["id"], status="open", closed_at=None, updated_at=services.now())
        services.bus.publish(
            "case.updated", case["id"], "guest reopened the case", services.now(), Audience()
        )
    await case_service.note_guest_message(tx, services, case, ev["at"], case["priority"])


async def _route_verification(tx: Tx, services: Any, batch: list[Row], routed: Routed) -> None:
    for ev in batch:
        rid = _ref(ev, "reservation_id", "reservationResourceId")
        case = await case_service.open_case_for(tx, rid) if rid else None
        if case:
            await _case_target(tx, routed, case)


# --------------------------------------------------------------------------- findings


async def _route_finding(tx: Tx, services: Any, batch: list[Row], routed: Routed) -> None:
    from app.routing.findings import route_finding

    for ev in batch:
        await route_finding(tx, services, ev, routed)


# --------------------------------------------------------------------------- the world


async def _sender(tx: Tx, by: str | None) -> dict[str, Any]:
    """Resolve the ``by`` field to a vendor, a worker, staff, an owner or a guest."""
    if not by:
        return {"type": "unknown"}
    worker = await tx.first(tx.select(vendor_workers, vendor_workers.c.name == by))
    if worker:
        return {
            "type": "vendor",
            "vendor_id": worker["vendor_id"],
            "worker_id": worker["id"],
            "name": by,
        }
    v = await tx.first(tx.select(vendors, sa.or_(vendors.c.name == by, vendors.c.legal_name == by)))
    if v:
        return {"type": "vendor", "vendor_id": v["id"], "worker_id": None, "name": by}
    p = await tx.first(tx.select(people, people.c.name == by))
    if p:
        kind = {"Owner": "owner", "Employee": "staff", "System": "system", "Tool": "system"}.get(
            p["type"], "other"
        )
        return {"type": kind, "person_id": p["id"], "name": by, "team": p["team"]}
    if by.lower() in ("guest",):
        return {"type": "guest"}
    if by.lower() == "system":
        return {"type": "system"}
    return {"type": "unknown", "name": by}


async def _vendor_tickets(
    tx: Tx, vendor_id: int, worker_id: int | None, now: datetime
) -> list[Row]:
    rows = await tx.all(
        tx.select(
            tickets,
            tickets.c.owner_type == "vendor",
            tickets.c.owner_ref == str(vendor_id),
            tickets.c.status.in_(OPEN_TICKET_STATUSES),
        ).order_by(tickets.c.planned_at.nulls_last())
    )
    today = now.astimezone(BERLIN).date()
    if worker_id:
        mine = [r for r in rows if r["worker_id"] in (None, worker_id)]
        rows = mine or rows
    todays = [
        r for r in rows if r["planned_at"] and r["planned_at"].astimezone(BERLIN).date() == today
    ]
    return todays or rows


async def _pick_by_text(
    tx: Tx, rows: list[Row], text: str, now: datetime | None = None
) -> Row | None:
    if len(rows) == 1:
        return rows[0]
    low = text.lower()
    for r in rows:
        unit = await tx.get(units, r["unit_id"]) if r["unit_id"] else None
        if unit and any(w in low for w in unit["name"].lower().split()[1:] if len(w) > 2):
            return r
    # The job they are working on: accepted, planned closest before now.
    started = [r for r in rows if r["status"] in ("accepted", "blocked") and r["planned_at"]]
    if now and started:
        before = [r for r in started if r["planned_at"] <= now] or started
        return max(before, key=lambda r: r["planned_at"])
    return None


async def _vendor_note(
    tx: Tx, services: Any, ev: Row, sender: dict[str, Any], routed: Routed
) -> bool:
    from app.db.models import planning_work
    from app.planning.service import lock_calendar, request_replan
    from app.tickets.service import add_update, notify_sessions, transition

    await lock_calendar(tx)
    now = services.now()
    rows = await _vendor_tickets(tx, sender["vendor_id"], sender.get("worker_id"), now)
    text = ev["text"] or ""
    low = text.lower()
    if (
        re.search(r"boiler room|central heating|zentralheizung|heizungskeller|notice|aushang", low)
        and rows
    ):
        # A note about the building's heating belongs to the building fault, not the job.
        unit = await tx.get(units, rows[0]["unit_id"]) if rows[0]["unit_id"] else None
        if unit:
            f = await tx.first(
                tx.select(
                    faults,
                    faults.c.status == "open",
                    faults.c.family == "heating",
                    faults.c.scope_id.in_([unit["building_id"], unit["property_id"]]),
                )
            )
            if f:
                await _fault_target(tx, routed, f["id"], note=f"note from {sender['name']}")
                return True
    ticket = await _pick_by_text(tx, rows, text, now)
    if ticket is None:
        return False
    await add_update(
        tx,
        ticket["id"],
        by=sender["name"],
        kind="note",
        body={"note": text, "event_id": ev["id"]},
        at=now,
    )
    what = "note"
    if await tx.get(planning_work, ticket["id"]):
        if re.search(r"only at|part arrives|cannot|kann nicht", low):
            await request_replan(
                tx, services, [ticket["unit_id"]], "worker_report", key=f"worker-report:{ev['id']}"
            )
        await notify_sessions(
            tx, services, ticket, what, by=sender["name"], extra={"note": text[:300]}
        )
        return True
    if re.search(r"set[s]? the .*job to finished|finished|erledigt|fertig", low) and ticket[
        "status"
    ] in ("accepted", "offered", "open", "blocked"):
        ticket = await transition(
            tx,
            services,
            ticket,
            "done_claimed",
            by=sender["name"],
            result={"note": text, "checklist": "all items ticked" in low},
        )
        what = "done_claimed"
    elif m := re.search(r"only at (\d{1,2}:\d{2}) instead of (\d{1,2}:\d{2})", low):
        local = (ticket["planned_at"] or now).astimezone(BERLIN)
        hh, mm = map(int, m.group(1).split(":"))
        new_at = local.replace(hour=hh, minute=mm)
        ticket = await transition(
            tx,
            services,
            ticket,
            ticket["status"],
            by=sender["name"],
            planned_at=new_at,
            due_at=new_at,
        )
        what = "rescheduled"
    elif re.search(r"part arrives|no safe temporary fix|ersatzteil|locked|cannot|kann nicht", low):
        what = "blocked"
    await notify_sessions(tx, services, ticket, what, by=sender["name"], extra={"note": text[:300]})
    return True


async def _route_world(tx: Tx, services: Any, batch: list[Row], routed: Routed) -> None:
    """Phone calls, emails, vendor notes, cleaning, partner updates."""
    from app.investigations.service import MODEL_TIER, investigation, should_investigate

    ev = batch[0]
    now = services.now()
    if ev["investigation"] or (should_investigate(ev) and services.llm.tiers_from(MODEL_TIER)):
        await investigation(tx, services, ev)
        return
    if (ev["refs"] or {}).get("linked_by_hand"):
        linked_cid = (ev["refs"] or {}).get("case_id")
        linked_fid = (ev["refs"] or {}).get("fault_id")
        if linked_cid:
            case = await tx.get(cases, int(linked_cid))
            if case:
                await _case_target(tx, routed, case)
                return
        if linked_fid:
            fault = await tx.get(faults, int(linked_fid))
            if fault:
                await _fault_target(tx, routed, fault)
                return
    sender = await _sender(tx, ev["by_name"])
    await _set_event(tx, ev, sender_type=sender["type"], vendor_id=sender.get("vendor_id"))
    text = ev["text"] or ""
    owner_mould_message = sender["type"] == "owner" and thing_of(text) == "mould"
    if sender["type"] == "vendor" and await _vendor_note(tx, services, ev, sender, routed):
        return
    if sender["type"] == "staff":
        # Field Ops staff are workers of the internal vendor too.
        w = await tx.first(
            tx.select(vendor_workers, vendor_workers.c.pack_ref == sender.get("person_id"))
        )
        if w and await _vendor_note(
            tx,
            services,
            ev,
            {
                "type": "vendor",
                "vendor_id": w["vendor_id"],
                "worker_id": w["id"],
                "name": sender["name"],
            },
            routed,
        ):
            return
    rid = _ref(ev, "reservationResourceId", "reservation_id")
    rsv = await tx.get(reservations, rid) if rid else None
    if rsv is None and sender["type"] == "guest":
        rsv = await _live_stay_by_name(tx, now, text)
    if rsv is not None and sender["type"] != "owner":
        case, _ = await case_service.ensure_case(tx, services, reservation_id=rsv["resource_id"])
        if ev["kind"] == "phone_call":
            await tx.set(
                cases,
                case["id"],
                flags=sorted(set(case["flags"] or []) | {"called"}),
                last_guest_message_at=ev["at"],
            )
        await _case_target(tx, routed, case)
        return
    places = await PlaceIndex.build(tx)
    place = places.resolve(text)
    # An outside party answering an outside request (building management, owner).
    if not owner_mould_message and (
        re.search(r"building management|hausverwaltung|\bhv\b", text.lower())
        or sender["type"] in ("owner", "system")
    ):
        open_req = await tx.all(
            tx.select(
                tickets,
                tickets.c.type == "outside_request",
                tickets.c.status.in_(OPEN_TICKET_STATUSES),
            ).order_by(tickets.c.id.desc())
        )
        if sender["type"] == "owner":
            open_req = [
                t
                for t in open_req
                if sender["name"].split()[0].lower() in (t["owner_ref"] or "").lower()
            ] or open_req
        if open_req:
            from app.tickets.service import add_update, notify_sessions

            t = open_req[0]
            await add_update(
                tx, t["id"], by=ev["by_name"] or "outside", kind="note", body={"note": text}, at=now
            )
            await notify_sessions(
                tx,
                services,
                t,
                "answered",
                by=ev["by_name"] or "outside",
                extra={"note": text[:300]},
            )
            if place is None:
                return
    if place is not None and not owner_mould_message:
        scope_ids = [place.scope_id] + ([place.property_id] if place.property_id else [])
        f = await tx.first(
            tx.select(faults, faults.c.status == "open", faults.c.scope_id.in_(scope_ids)).order_by(
                faults.c.id.desc()
            )
        )
        if f:
            await _fault_target(tx, routed, f["id"])
            return
        if place.scope_type == "unit":
            stay = await _stay_in_unit(tx, place.scope_id, now)
            if stay:
                case, _ = await case_service.ensure_case(
                    tx, services, reservation_id=stay["resource_id"]
                )
                await _case_target(tx, routed, case)
                return
    if sender["type"] == "owner":
        # An owner is passed to Property Management and never placed in a guest's session.
        from app.tickets.service import create

        unit_ids = place.unit_ids if place else []
        await create(
            tx,
            services,
            type="handover",
            title=f"Owner {sender['name']} called or wrote",
            owner_type="team",
            owner_ref="property_management_at"
            if "wien" in text.lower() or "vienna" in text.lower()
            else "property_management_de",
            unit_id=unit_ids[0] if len(unit_ids) == 1 else None,
            brief={"body": text},
            goal_key=f"owner:{sender.get('person_id')}:{now.date().isoformat()}:{ev['id']}",
        )
        return
    if should_investigate(ev):
        await investigation(tx, services, ev)
    else:
        routed.unlinked = True


async def _stay_in_unit(tx: Tx, unit_id: str, now: datetime) -> Row | None:
    today = now.astimezone(BERLIN).date()
    return await tx.first(
        tx.select(
            reservations,
            reservations.c.unit_id == unit_id,
            reservations.c.lifecycle_state.in_(LIVE),
            reservations.c.arrival_date <= today,
            reservations.c.departure_date >= today,
        ).order_by(reservations.c.arrival_date.desc())
    )


async def _route_device(tx: Tx, services: Any, batch: list[Row], routed: Routed) -> None:
    from app.routing.devices import route_device

    for ev in batch:
        await route_device(tx, services, ev, routed)


async def _route_stay_event(tx: Tx, services: Any, batch: list[Row], routed: Routed) -> None:
    """Arrival and checkout update the stay; a case for it hears about it."""
    from app.planning.demand import at
    from app.planning.service import lock_calendar, record_checkout
    from app.timeutil import tz_for_unit

    ev = batch[0]
    rid = _ref(ev, "reservationResourceId", "reservation_id")
    await lock_calendar(tx)
    rsv = await tx.get(reservations, rid) if rid else None
    if rsv is None:
        routed.unlinked = True
        return
    if rsv["lifecycle_state"] == "cancelled" or (
        ev["kind"] == "arrival" and rsv["lifecycle_state"] == "post_checkout"
    ):
        return
    if ev["kind"] == "checkout" and ev["at"] < at(
        rsv, "arrival", await tz_for_unit(tx, rsv["unit_id"])
    ):
        routed.unlinked = True
        return
    first_checkout = ev["kind"] == "checkout" and await record_checkout(tx, services, rsv, ev)
    if ev["kind"] == "checkout" and not first_checkout:
        return
    state = {"arrival": "during_stay", "checkout": "post_checkout"}.get(ev["kind"])
    update_vals: dict[str, Any] = {}
    if state:
        update_vals["lifecycle_state"] = state
    if ev["kind"] == "arrival":
        update_vals["actual_checkin_at"] = services.now()
    elif ev["kind"] == "checkout":
        update_vals["actual_checkout_at"] = services.now()
    if update_vals:
        await tx.execute(
            tx.update(reservations, reservations.c.resource_id == rid).values(**update_vals)
        )
    if first_checkout:
        # The departure clean can start now; the vendor is told.
        from app.inventory import service as inv_service
        from app.stays.lifecycle import evaluate_stay
        from app.tickets.service import by_goal_key, notify_sessions

        await inv_service.return_stay_reusables(tx, rid, now=services.now())
        clean = await by_goal_key(tx, f"reservation:{rid}:departure_clean")
        if clean:
            await notify_sessions(tx, services, clean, "guest_left", by="system")
        updated_rsv = await tx.get(reservations, rid)
        if updated_rsv is not None:
            await evaluate_stay(tx, services, updated_rsv, force_events={"stay.after_departure"})
    case = await case_service.open_case_for(tx, rid)
    if case:
        await _case_target(tx, routed, case)
    # A stay touched by an open fault gets the fault session's attention too.
    for imp in await tx.all(tx.select(impacts, impacts.c.reservation_id == rid)):
        f = await tx.get(faults, imp["fault_id"])
        if f and f["status"] == "open":
            await _fault_target(tx, routed, f["id"], note=f"{ev['kind']} of an affected stay")


async def _route_automation(tx: Tx, services: Any, batch: list[Row], routed: Routed) -> None:
    """The automatic check-in message goes out unless the engine held it."""
    from app.db.models import conversations

    ev = batch[0]
    rid = _ref(ev, "reservationResourceId", "reservation_id")
    if not rid:
        return
    convs = await tx.all(tx.select(conversations, conversations.c.reservation_id == rid))
    for c in convs:
        for m in await tx.all(
            tx.select(
                messages,
                messages.c.conversation_id == c["id"],
                messages.c.category == "checkin_guide",
                messages.c.delivery_status == "scheduled",
            )
        ):
            await tx.set(messages, m["id"], delivery_status="delivered", at=services.now())
    case = await case_service.open_case_for(tx, rid)
    if case:
        await _case_target(tx, routed, case)


async def _route_new_booking(tx: Tx, services: Any, batch: list[Row], routed: Routed) -> None:
    from app.planning.service import lock_calendar, request_replan
    from app.routing.bookings import record_new_booking

    await lock_calendar(tx)
    for ev in batch:
        reservation_id = await record_new_booking(tx, services, ev)
        if reservation_id and (reservation := await tx.get(reservations, reservation_id)):
            await request_replan(
                tx,
                services,
                [reservation["unit_id"]],
                "new_booking",
                key=f"booking:{ev['id']}",
            )


async def _route_booking_updated(tx: Tx, services: Any, batch: list[Row], routed: Routed) -> None:
    from app.planning.service import lock_calendar, request_replan
    from app.routing.bookings import update_booking_window

    await lock_calendar(tx)
    for ev in batch:
        if stay := await update_booking_window(tx, ev):
            await request_replan(
                tx, services, [stay["unit_id"]], "booking_updated", key=f"booking-update:{ev['id']}"
            )


async def _route_outside_world(tx: Tx, services: Any, batch: list[Row], routed: Routed) -> None:
    """Handle structured advisories and investigate plain external reports."""
    from app.db.models import properties
    from app.investigations.service import MODEL_TIER, investigation
    from app.routing.advisories import record_advisory

    ev = batch[0]
    text = ev["text"] or ""
    refs = ev["refs"] or {}
    if "readiness_advisory" in refs and not ev["investigation"]:
        await record_advisory(tx, services, ev)
        return
    legacy_outage = re.search(
        r"\bprovider\b[^.\n]*\b(fiber|fibre|internet|dsl|glasfaser)\s+outage\b", text, re.I
    )
    if (
        ev["investigation"]
        or not legacy_outage
        or (ev["source"] != "replay" and services.llm.tiers_from(MODEL_TIER))
    ):
        if await investigation(tx, services, ev, offline_advisory=True) is None:
            routed.unlinked = True
        return

    m = re.search(r"\b(\d{4,5})\b", text)
    postcode = m.group(1) if m else None

    props = (
        await tx.all(
            tx.select(
                properties, properties.c.layer == "property", properties.c.postcode == postcode
            )
        )
        if postcode
        else []
    )
    if not props:
        await investigation(tx, services, ev, offline_advisory=True)
        return
    eta = None
    if t := re.search(r"expected fix (\d{1,2}:\d{2})", text):
        hh, mm = map(int, t.group(1).split(":"))
        eta = services.now().astimezone(BERLIN).replace(hour=hh, minute=mm, second=0, microsecond=0)
    family = "internet"
    for p in props:
        fault, created = await fault_service.open_fault(
            tx,
            services,
            kind="fault",
            scope="property",
            scope_id=p["resource_id"],
            symptom=text[:200],
            title=f"Provider outage around {postcode}",
            family=family,
            owner_party="provider",
            owner_team="property_management_de",
            eta_at=eta,
            eta_status="claimed" if eta else "unknown",
            effective_from=ev["at"],
            source_ref=f"event:{ev['id']}",
            goal_key=f"outage:{family}:{p['resource_id']}:{ev['at'].date().isoformat()}",
        )
        for stay in await fault_service.overlapping_stays(tx, fault, services.now()):
            case, _ = await case_service.ensure_case(
                tx, services, reservation_id=stay["resource_id"]
            )
            await fault_service.add_impact(tx, fault["id"], stay["resource_id"], case["id"])
        await _fault_target(tx, routed, fault["id"])


async def _route_operational(tx: Tx, services: Any, batch: list[Row], routed: Routed) -> None:
    from app.investigations.service import investigation

    if await investigation(tx, services, batch[0]) is None:
        routed.unlinked = True


async def _route_review(tx: Tx, services: Any, batch: list[Row], routed: Routed) -> None:
    ev = batch[0]
    rid = _ref(ev, "reservationResourceId", "reservation_id")
    case = await case_service.open_case_for(tx, rid) if rid else None
    if case:
        await tx.set(cases, case["id"], flags=sorted(set(case["flags"] or []) | {"review_posted"}))
        await _case_target(tx, routed, case)
    else:
        routed.unlinked = True


async def _route_staff(tx: Tx, services: Any, batch: list[Row], routed: Routed) -> None:
    await _route_session(tx, services, batch, routed)


async def _route_policy(tx: Tx, services: Any, batch: list[Row], routed: Routed) -> None:
    drop = getattr(services.permission, "drop_cache", None)
    if drop:
        drop()


async def _route_notification(tx: Tx, services: Any, batch: list[Row], routed: Routed) -> None:
    for ev in batch:
        nid = _ref(ev, "id", "notification_id")
        status = _ref(ev, "status")
        if nid and status:
            updated = await tx.all(
                tx.update(messages, messages.c.notification_id == nid)
                .values(delivery_status=status)
                .returning(messages.c.id, messages.c.case_id)
            )
            for message in updated:
                publish_delivery_update(tx, services, message["id"])
            if status == "failed" and updated:
                case_id = updated[0]["case_id"]
                case = await tx.get(cases, case_id) if case_id else None
                if case:
                    await _case_target(tx, routed, case)


async def _route_unlinked(tx: Tx, services: Any, batch: list[Row], routed: Routed) -> None:
    routed.unlinked = True


ROUTES = {
    "guest_message": _route_guest_message,
    "voice_turn": _route_voice_turn,
    "phone_call": _route_world,
    "email": _route_world,
    "technician_note": _route_world,
    "partner_update": _route_world,
    "cleaning": _route_world,
    "device_event": _route_device,
    "arrival": _route_stay_event,
    "checkout": _route_stay_event,
    "automation": _route_automation,
    "new_booking": _route_new_booking,
    "booking_updated": _route_booking_updated,
    "outside_world": _route_outside_world,
    "operational_message": _route_operational,
    "review": _route_review,
    "finding": _route_finding,
    "ticket_update": _route_ticket_update,
    "fault_update": _route_fault_update,
    "decision_result": _route_session,
    "timer": _route_session,
    "feedback": _route_feedback,
    "staff_message": _route_staff,
    "verification_result": _route_verification,
    "notification_status": _route_notification,
    "policy_changed": _route_policy,
}


async def link_event(
    tx: Tx, services: Any, event_id: int, *, case_id: int | None, fault_id: int | None
) -> list[int]:
    """``POST /events/{id}/link``: attach an unlinked event by hand and requeue it."""
    ev = await tx.get(events, event_id)
    if not ev:
        raise LookupError("event")
    refs = dict(ev["refs"] or {})
    if case_id:
        case = await tx.get(cases, case_id)
        if not case:
            raise LookupError("case")
        if case["reservation_id"]:
            refs["reservationResourceId"] = case["reservation_id"]
        refs["case_id"] = case_id
    if fault_id:
        fault = await tx.get(faults, fault_id)
        if not fault:
            raise LookupError("fault")
        refs["fault_id"] = fault_id
    refs["linked_by_hand"] = True
    await tx.execute(
        tx.update(events, events.c.id == event_id).values(refs=refs, status="queued", error=None)
    )
    services.wake.set()
    return [event_id]


__all__ = ["Routed", "Target", "attach_needs", "link_event", "route"]
