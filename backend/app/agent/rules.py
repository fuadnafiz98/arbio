"""What code does in a turn without a model.

``apply_without_model``: heartbeats, a "thanks", proof from the guest, fault updates
to every affected stay, closing a fault on proof of repair.
``end_of_turn``: proofs and closing rules, every open need waits on someone, a guest
who is owed a reply gets one, a next wake is scheduled, stuck cases go to a person.
"""

import re
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any

import sqlalchemy as sa

from app.agent.handover import hand_over
from app.cases import service as case_service
from app.db.models import (
    OPEN_TICKET_STATUSES,
    agent_sessions,
    cases,
    decisions,
    faults,
    messages,
    needs,
    payouts,
    pending_calls,
    precedents,
    reservation_changes,
    reservations,
    scheduled_tasks,
    ticket_links,
    tickets,
)
from app.db.session import Row, Tx
from app.events.stream import Audience
from app.faults import service as fault_service
from app.messages.acknowledgment import ACKNOWLEDGMENT
from app.playbooks import store as playbook_store
from app.playbooks.schema import Proof
from app.replies.brief import Brief, Point
from app.routing.devices import record_proof
from app.routing.leak import ACTIVE_LEAK, LEAK_ASSESSMENT, active_leak_excerpt
from app.routing.split import extract_observations, is_followup
from app.tickets import service as ticket_service
from app.tickets.proof import jobs_for_need, repair_work_proven
from app.timeutil import DEFAULT_ZONE as BERLIN
from app.tools.registry import ToolCtx

CONFIRMS = re.compile(
    r"it is back|it'?s back|works now|working now|it works|we are in\b|we'?re in\b|i am in\b|i'?m in\b|got in|"
    r"funktioniert( wieder)?|geht wieder|wir sind drin|thank you,? (that|it) worked|solved|resolved",
    re.I,
)
REPAIRED = re.compile(
    r"repair confirmed|repaired|fixed|works again|abgeschlossen|wieder in betrieb|funktionier\w* wieder|is back on",
    re.I,
)
THANKS = re.compile(
    r"^\W*(thanks?( you)?( so much| very much)?|danke( schön| sehr)?|grazie|merci|ok(ay)?|great|perfect|super)\W*$",
    re.I,
)


async def _guest_confirms(tx: Tx, case: Row, text: str) -> bool:
    if not CONFIRMS.search(text) or extract_observations(text).get("guest.says_fixed") is False:
        return False
    rows = await tx.all(tx.select(needs, needs.c.case_id == case["id"], needs.c.status == "open"))
    for n in rows:
        if (
            "guest_confirms"
            in Proof.model_validate(n["proof"] or {"any_of": ["guest_confirms"]}).terms()
        ):
            await record_proof(tx, n, "guest_confirms")
    return bool(rows)


async def _expire_offers(tx: Tx, ctx: ToolCtx) -> int:
    """An offer not accepted by its answer_by time goes back for the next vendor."""
    from app.planning.service import lock_calendar

    await lock_calendar(tx)
    where = [tickets.c.status == "offered", tickets.c.answer_by <= ctx.now()]
    if ctx.case:
        where.append(tickets.c.case_id == ctx.case["id"])
    elif ctx.fault:
        where.append(tickets.c.fault_id == ctx.fault["id"])
    n = 0
    for t in await tx.all(tx.select(tickets, *where)):
        vendor_id = int(t["owner_ref"]) if str(t["owner_ref"]).isdigit() else None
        excluded = sorted(
            set(t["excluded_vendor_ids"] or []) | ({vendor_id} if vendor_id else set())
        )
        from app.vendors import store as vendor_store

        team = (
            await vendor_store.pm_team_for_unit(tx, ctx.services, t["unit_id"])
            if t["unit_id"]
            else "property_management_de"
        )
        t = await ticket_service.transition(
            tx,
            ctx.services,
            t,
            "open",
            by="engine",
            owner_type="team",
            owner_ref=team,
            excluded_vendor_ids=excluded,
            **({"worker_id": None, "planned_at": None} if t["kind"] == LEAK_ASSESSMENT else {}),
        )
        await ticket_service.add_update(
            tx,
            t["id"],
            by="engine",
            kind="note",
            body={"outcome": "unanswered", "vendor_id": vendor_id},
            at=ctx.now(),
        )
        await ticket_service.notify_sessions(tx, ctx.services, t, "expired", by="engine")
        n += 1
    return n


async def _reoffer_declined_ticket(tx: Tx, ctx: ToolCtx, ticket_id: int) -> bool:
    """Code reaction: on decline or expiry, offer to the next vendor with no model call.

    An emergency-rate candidate becomes a choice decision. After two failed offers or with no
    candidate left, the ticket stays open with the PM team behind the case.
    """
    from app.gate.hard_rules import stay_live_at
    from app.tickets import decisions as decision_tickets
    from app.vendors import match as vendor_match
    from app.vendors import store as vendor_store

    t = await tx.get(tickets, ticket_id)
    if t and t["kind"] == LEAK_ASSESSMENT:
        return True  # Keep the exception with Property Management after the no-cost offer ends.
    if (
        t is None
        or t["type"] != "job"
        or t["status"] != "open"
        or not t["trade"]
        or not t["unit_id"]
    ):
        return False
    excluded = list(t["excluded_vendor_ids"] or [])
    if len(excluded) >= 2:
        # After two failed offers, leave with Property Management.
        return True
    now = ctx.now()
    window_start = t["planned_at"] or now
    window_end = window_start + timedelta(hours=8)
    found = await vendor_match.find_vendors(
        tx,
        ctx.services,
        trade=t["trade"],
        skills=list(t["skills"] or []),
        unit_id=t["unit_id"],
        window_from=window_start,
        window_to=window_end,
        exclude_vendor_ids=excluded,
    )
    candidates = found.get("candidates") or []
    if not candidates:
        return True

    # Hard rule 2: if flat is occupied at window_start and no entry consent exists, ask guest first.
    stay = await stay_live_at(tx, t["unit_id"], window_start)
    if stay is not None:
        # Leave to guest consent flow (re-offer into occupied flat waits for guest's yes).
        return False

    top = candidates[0]
    avail = top.get("availability") or {}
    if avail.get("mode") == "emergency" and avail.get("callout_eur"):
        team = await vendor_store.pm_team_for_unit(tx, ctx.services, t["unit_id"])
        await decision_tickets.request(
            tx,
            ctx.services,
            kind="choice",
            title=f"Approve emergency call-out for {t['title']}",
            approver_type="team",
            approver_ref=team,
            question=f"Offer {t['title']} to {top['name']} at {avail['callout_eur']} EUR call-out?",
            why="Next vendor is only available at an emergency rate.",
            options=[
                {
                    "id": "now",
                    "label": f"{top['name']} now ({avail['callout_eur']} EUR call-out)",
                    "amount_eur": avail["callout_eur"],
                    "args": {"vendor_id": top["vendor_id"]},
                },
                {
                    "id": "regular",
                    "label": f"{top['name']} at next regular slot ({avail.get('next_regular')})",
                    "args": {
                        "vendor_id": top["vendor_id"],
                        "planned_at": avail.get("next_regular"),
                    },
                },
            ],
            case_ids=list(t["case_ids"] or ([t["case_id"]] if t["case_id"] else [])),
            fault_id=t["fault_id"],
            need_id=t["need_id"],
            unit_id=t["unit_id"],
            reservation_id=t["reservation_id"],
        )
        return True

    answer_by = now + timedelta(minutes=30)
    await ticket_service.transition(
        tx,
        ctx.services,
        t,
        "offered",
        by="engine",
        owner_type="vendor",
        owner_ref=str(top["vendor_id"]),
        vendor_reason="next_candidate_after_decline",
        offer_count=int(t["offer_count"] or 0) + 1,
        answer_by=answer_by,
        candidates=candidates[:5],
    )
    await ticket_service.add_update(
        tx,
        t["id"],
        by="engine",
        kind="change",
        body={"offered_to_vendor_id": top["vendor_id"], "reason": "auto_next_candidate"},
        at=now,
    )
    await tx.insert(
        scheduled_tasks,
        {
            "name": f"wake: check offer ticket {t['id']}",
            "handler": "wake_session",
            "params": {
                "session_id": ctx.session_id,
                "case_id": ctx.case_id,
                "fault_id": ctx.fault_id,
                "note": f"Check whether {top['name']} accepted ticket {t['id']}",
                "ticket_id": t["id"],
            },
            "schedule_kind": "once",
            "schedule_value": answer_by.isoformat(),
            "next_run_at": answer_by,
            "case_id": ctx.case_id,
            "fault_id": ctx.fault_id,
            "created_by": "agent",
            "max_runs": 1,
            "reason": "auto-reoffer answer_by deadline",
        },
    )
    return True


async def _expire_inventory_approvals(tx: Tx, ctx: ToolCtx) -> int:
    """Expire unanswered owner_consent inventory requests at decide_by and escalate to PM."""
    from app.inventory import service as inv_service
    from app.tickets import service as ticket_service
    from app.vendors import store as vendor_store

    where = [
        tickets.c.type == "decision",
        tickets.c.kind == "owner_consent",
        tickets.c.status == "open",
        tickets.c.decide_by.isnot(None),
        tickets.c.decide_by <= ctx.now(),
    ]
    if ctx.case:
        where.append(tickets.c.case_ids.any(ctx.case["id"]))
    n = 0
    for t in await tx.all(tx.select(tickets, *where)):
        dec = t["decision"] or {}
        if not dec.get("inventory_item_id"):
            continue
        await inv_service.release_for_decision(
            tx,
            t["id"],
            new_status="expired",
            reason="owner approval timed out",
            now=ctx.now(),
        )
        t = await ticket_service.transition(
            tx,
            ctx.services,
            t,
            "expired",
            by="engine",
            result={"answer": "expired", "reason": "No response from property owner by deadline"},
        )
        await tx.execute(
            tx.update(
                pending_calls,
                pending_calls.c.ref_id == t["id"],
                pending_calls.c.resolved_at.is_(None),
            ).values(
                resolved_at=ctx.now(),
                outcome={"answer": "expired", "reason": "owner approval timed out"},
            )
        )
        team = (
            await vendor_store.pm_team_for_unit(tx, ctx.services, t["unit_id"])
            if t["unit_id"]
            else "property_management_de"
        )
        await ticket_service.create(
            tx,
            ctx.services,
            type="handover",
            title=f"Follow up on extra {dec.get('inventory_item_name') or 'item'} (owner did not reply)",
            brief={"body": t["title"], "expired_decision_ticket_id": t["id"]},
            owner_type="team",
            owner_ref=team,
            case_id=t["case_id"],
            need_id=t["need_id"],
            unit_id=t["unit_id"],
            reservation_id=t["reservation_id"],
            goal_key=f"inventory:timeout:{t['id']}",
        )
        await ticket_service.notify_sessions(tx, ctx.services, t, "expired", by="engine")
        n += 1
    return n


async def apply_without_model(
    ctx: ToolCtx, batch: list[Row], resumed: list[dict[str, Any]]
) -> bool:
    services = ctx.services
    kinds = {e["kind"] for e in batch}
    text = "\n".join(e["text"] or "" for e in batch)
    if len(batch) == 1 and await _report_completed_job(ctx, batch[0]):
        return True
    if "checkout" in kinds and ctx.case and ctx.case["reservation_id"]:
        from app.inventory import service as inv_service

        async with services.db.tx() as tx:
            await inv_service.return_stay_reusables(
                tx, ctx.case["reservation_id"], now=services.now()
            )
    if "timer" in kinds:
        async with services.db.tx() as tx:
            if await _expire_offers(tx, ctx):
                return True  # the expiry is a ticket update; the next turn re-plans
            if await _expire_inventory_approvals(tx, ctx):
                return False  # let this turn inform the guest right away
    if kinds <= {"ticket_update"} and not resumed:
        handled_all = True
        saw_decline = False
        async with services.db.tx() as tx:
            for e in batch:
                refs = e["refs"] or {}
                what = refs.get("what")
                if what in ("declined", "expired", "handed_back") and refs.get("ticket_id"):
                    saw_decline = True
                    if not await _reoffer_declined_ticket(tx, ctx, int(refs["ticket_id"])):
                        handled_all = False
                elif what not in {"created", "note", "guest_left"}:
                    handled_all = False
        if saw_decline and handled_all:
            return True
    async with services.db.tx() as tx:
        if ctx.case:
            if kinds <= {"feedback"}:
                for e in batch:
                    refs = e["refs"] or {}
                    need = await tx.get(needs, refs.get("need_id")) if refs.get("need_id") else None
                    if need and need["case_id"] == ctx.case["id"] and refs.get("solved"):
                        await record_proof(tx, need, "guest_confirms")
                return all((e["refs"] or {}).get("solved") for e in batch)
            if kinds <= {"guest_message", "voice_turn"}:
                confirmed = await _guest_confirms(tx, ctx.case, text)
                if not confirmed and await _tell_guest_leak_assessment(tx, ctx, batch, text):
                    return True
                open_needs = await tx.count(
                    needs, needs.c.case_id == ctx.case["id"], needs.c.status == "open"
                )
                if THANKS.match(text.strip()) and open_needs == 0:
                    await tx.set(
                        cases, ctx.case["id"], last_reply_at=services.now(), first_reply_due_at=None
                    )
                    return True
                if confirmed and len(text) < 80:
                    return False  # a short "it works" still gets a short reply
                if (
                    not confirmed
                    and all(
                        is_followup((e["text"] or "").lower(), standalone=True)
                        and not e["attachments"]
                        for e in batch
                    )
                    and extract_observations(text).get("guest.says_fixed") is not False
                    and await _answer_repair_status(tx, ctx, batch[-1]["id"])
                ):
                    return True
            if kinds <= {"arrival", "checkout", "automation", "device_event"} and not resumed:
                return not await _needs_attention(tx, ctx)
            if kinds <= {"ticket_update"} and not resumed:
                whats = {(e["refs"] or {}).get("what") for e in batch}
                if whats <= {"created", "note", "guest_left"}:
                    return True
                # An estimate-only job advances via its vendor and owner endpoints.
                # The end-of-turn proof check asks the guest when the work is proven.
                if whats <= {
                    "accepted",
                    "quote_approval_requested",
                    "quote_approved",
                    "entry_requested",
                    "entry_granted",
                    "proven",
                }:
                    for event in batch:
                        job = await tx.get(tickets, (event["refs"] or {}).get("ticket_id"))
                        if job is None or not (job["brief"] or {}).get("quote_required"):
                            break
                        if (event["refs"] or {}).get("what") == "quote_approved":
                            await _tell_guest_repair_approved(ctx, tx, event, job)
                    else:
                        return True
        if ctx.fault:
            f = ctx.fault
            if (
                kinds & {"email", "phone_call", "technician_note"}
                and REPAIRED.search(text)
                and f["owner_party"] == "building_management"
            ):
                await fault_service.close(
                    tx, services, f["id"], by="building_management", proof="staff_note"
                )
                return True
            if f["family"] in ("heating", "access", "internet", "outside") and kinds <= {
                "finding",
                "timer",
                "arrival",
                "checkout",
                "ticket_update",
                "email",
                "phone_call",
                "technician_note",
                # A fault opened from outside news has no guest of its own: each
                # affected stay hears the estimate through its own case.
                "outside_world",
            }:
                await _tell_affected(tx, ctx, batch)
                if f["family"] == "heating" and kinds & {"ticket_update"}:
                    return False
                return f["family"] != "internet" or not (kinds & {"finding"})
    return False


async def _tell_guest_leak_assessment(tx: Tx, ctx: ToolCtx, batch: list[Row], text: str) -> bool:
    from app.tools.guest import send_brief

    if (
        ctx.mode != "agent"
        or not ctx.need
        or ctx.need["hypothesis"] != ACTIVE_LEAK
        or not active_leak_excerpt(text)
        or {"danger", "health", "person_leads"} & set(ctx.case["flags"] or [])
    ):
        return False
    other_need = await tx.count(
        needs,
        needs.c.case_id == ctx.case_id,
        needs.c.status == "open",
        needs.c.id != ctx.need["id"],
        needs.c.source_event_id.in_([event["id"] for event in batch]),
    )
    if other_need:
        return False
    job = next(
        (
            job
            for job in await jobs_for_need(tx, ctx.need)
            if job["kind"] == LEAK_ASSESSMENT
            and job["status"] in {"offered", "accepted"}
            and job["owner_type"] == "vendor"
            and job["cost_estimate_eur"] is None
        ),
        None,
    )
    if not job:
        return False
    await send_brief(
        ctx,
        tx,
        Brief(
            kind="update",
            need_ids=[ctx.need["id"]],
            points=[
                Point(
                    key="leak_assessment_requested",
                    text_en="We’ve asked a technician to assess the water leak. Please meet them at the door.",
                    need_id=ctx.need["id"],
                    source=f"ticket:{job['id']}",
                )
            ],
        ),
        idem_key=f"leak-assessment:c{ctx.case_id}:e{batch[-1]['id']}",
    )
    return True


async def _answer_repair_status(tx: Tx, ctx: ToolCtx, event_id: int) -> bool:
    """Status requests can be answered from the repair proof while the guest checks the result."""
    if not ctx.reservation_id:
        return False
    open_needs = await tx.all(
        tx.select(needs, needs.c.case_id == ctx.case_id, needs.c.status == "open")
    )
    if not open_needs or not all(
        need["situation_type"] == "something_broken"
        and "vendor_done_proven" in (need["proof_seen"] or [])
        and "guest_confirms" not in (need["proof_seen"] or [])
        for need in open_needs
    ):
        return False
    from app.tools.guest import send_brief

    await send_brief(
        ctx,
        tx,
        Brief(
            kind="update",
            need_ids=[need["id"] for need in open_needs],
            points=[
                Point(
                    key="repair_confirmation_pending",
                    text_en="The repair visit is complete. Could you confirm whether the repair solved the problem?",
                    need_id=need["id"],
                )
                for need in open_needs
            ],
        ),
        idem_key=f"repair-status:c{ctx.case_id}:e{event_id}",
    )
    return True


async def request_missing_entry_consent(ctx: ToolCtx) -> None:
    """Prompt for guest consent when a vendor job was left on hold."""
    if ctx.mode != "agent" or not ctx.reservation_id:
        return
    from app.gate import gate
    from app.tools.guest import AskConsent, Then
    from app.tools.registry import registry

    async with ctx.services.db.tx() as tx:
        case = await tx.get(cases, ctx.case_id)
        if not case or case["mode"] != "agent":
            return
        jobs = await tx.all(
            tx.select(
                tickets,
                tickets.c.case_id == ctx.case_id,
                tickets.c.reservation_id == ctx.reservation_id,
                tickets.c.type == "job",
                tickets.c.owner_type == "vendor",
                tickets.c.status == "on_hold",
                tickets.c.brief["waiting_for"].as_string() == "guest consent to enter",
            )
        )
        if not jobs:
            return
        assignment = tickets.c.decision["then"]
        requested = await tx.scalars(
            tx.select_cols(tickets, assignment["args"]["ticket_id"].as_string()).where(
                tickets.c.reservation_id == ctx.reservation_id,
                tickets.c.kind == "guest_consent",
                tickets.c.decision["consent_kind"].as_string() == "entry",
                assignment["tool"].as_string() == "assign_vendor",
            )
        )
        need_rows = await tx.all(tx.select(needs, needs.c.case_id == ctx.case_id))
    already_requested = set(requested)
    needs_by_id = {need["id"]: need for need in need_rows}
    for job in jobs:
        if str(job["id"]) in already_requested:
            continue
        question = f"May a technician enter the flat for {job['title']}?"
        result = await gate.submit(
            replace(ctx, need=needs_by_id.get(job["need_id"])),
            registry.get("ask_guest_consent"),
            AskConsent(
                kind="entry",
                question=question,
                then=Then(
                    tool="assign_vendor",
                    args={
                        "ticket_id": job["id"],
                        "vendor_id": int(job["owner_ref"]),
                        "worker_id": job["worker_id"],
                        "vendor_reason": job["vendor_reason"] or "Selected for the job",
                    },
                ),
                send_message=False,
            ),
            idem=f"job-entry-consent:{job['id']}",
        )
        if result.status == "done" and result.result.get("consent_ticket_id"):
            need_id = job["need_id"]
            ctx.staged_reply.add_brief(
                Brief(
                    kind="consent",
                    need_ids=[need_id] if need_id else [],
                    points=[
                        Point(
                            key="consent_request",
                            params={"question": question},
                            text_en=question,
                            need_id=need_id,
                        )
                    ],
                )
            )


async def _report_completed_job(ctx: ToolCtx, event: Row) -> bool:
    refs = event["refs"] or {}
    if (
        not ctx.reservation_id
        or event["kind"] != "ticket_update"
        or refs.get("what") != "proven"
        or not refs.get("ticket_id")
    ):
        return False
    from app.tools.guest import send_brief

    async with ctx.services.db.tx() as tx:
        job = await tx.get(tickets, refs["ticket_id"])
        if not job or (job["type"], job["owner_type"], job["status"]) != (
            "job",
            "vendor",
            "proven",
        ):
            return False
        if (job["brief"] or {}).get("quote_required"):
            return False  # The end-of-turn proof check sends the repair confirmation.
        linked_needs = await tx.all(
            tx.select(needs, needs.c.case_id == ctx.case_id).join(
                ticket_links,
                sa.and_(
                    ticket_links.c.subject_type == "need",
                    ticket_links.c.subject_id == needs.c.id,
                    ticket_links.c.ticket_id == job["id"],
                ),
            )
        )
        if not linked_needs:
            return False
        open_ids = [need["id"] for need in linked_needs if need["status"] == "open"]
        if open_ids:
            await send_brief(
                ctx,
                tx,
                Brief(
                    kind="update",
                    need_ids=open_ids,
                    points=[
                        Point(
                            key="vendor_completed",
                            text_en="The technician has completed the work.",
                            need_id=need_id,
                            source=f"ticket:{job['id']}",
                        )
                        for need_id in open_ids
                    ]
                    + [Point(key="ask_if_solved", text_en="Please let us know if this solves it.")],
                ),
                idem_key=f"vendor-completed:c{ctx.case_id}:e{event['id']}",
            )
        return True


async def _needs_attention(tx: Tx, ctx: ToolCtx) -> bool:
    if not ctx.case:
        return False
    return bool(await tx.count(needs, needs.c.case_id == ctx.case["id"], needs.c.status == "open"))


async def _tell_affected(tx: Tx, ctx: ToolCtx, batch: list[Row]) -> None:
    """A fault update goes to every affected stay whose time in the flat overlaps it.

    Each case hears about one estimate once: the decision record names the estimate.
    """
    f = await tx.get(faults, ctx.fault["id"])
    targets = []
    for imp in await fault_service.impacted(tx, f["id"]):
        if not imp["case_id"] or imp["state"] == "ruled_out":
            continue
        rsv = await tx.get(reservations, imp["reservation_id"])
        if rsv is None or not _overlaps(f, rsv):
            continue
        key = f"fault_update:{f['id']}:{f['eta_at'].isoformat() if f['eta_at'] else 'none'}:{f['eta_status']}"
        told = await tx.first(
            tx.select(decisions, decisions.c.case_id == imp["case_id"], decisions.c.decided == key)
        )
        if told:
            continue
        targets.append(imp["case_id"])
        await tx.insert(
            decisions,
            {
                "session_id": ctx.session_id,
                "case_id": imp["case_id"],
                "fault_id": f["id"],
                "actor": "agent",
                "decided": key,
                "verdict": "done",
                "level": "allow",
                "at": ctx.now(),
            },
        )
    if targets:
        await fault_service.emit_update(tx, ctx.services, f, "status", case_ids=targets)


def _overlaps(fault: Row, rsv: Row) -> bool:
    from datetime import time

    expected = ((rsv["raw"].get("guest") or {}).get("trip") or {}).get("estimatedArrivalTime")
    start = datetime.combine(
        rsv["arrival_date"], time.fromisoformat(expected or rsv["check_in_time"] or "15:00"), BERLIN
    )
    end = datetime.combine(
        rsv["departure_date"], time.fromisoformat(rsv["check_out_time"] or "11:00"), BERLIN
    )
    f_from = fault["effective_from"] or fault["created_at"]
    if fault["kind"] == "access_change":
        return start <= f_from <= end
    f_to = fault["eta_at"] or fault["effective_to"]
    if f_to is None:
        return f_from < end
    return f_from < end and start < f_to


async def _proofs(tx: Tx, ctx: ToolCtx, need: Row) -> set[str]:
    seen = set(need["proof_seen"] or [])
    jobs = await jobs_for_need(tx, need)
    if need["situation_type"] == "something_broken":
        seen.discard("vendor_done_proven")
        work_proven = repair_work_proven(jobs)
    else:
        work_proven = bool(jobs) and all(j["status"] == "proven" for j in jobs)
    if work_proven:
        seen.add("vendor_done_proven")
    elif jobs:
        seen.discard("vendor_done_proven")
    for j in jobs:
        for p in j["proof"] or []:
            if p.get("kind") == "photo":
                seen.add("photo")
            if p.get("kind") in ("staff_note",):
                seen.add("staff_note")
            if p.get("kind") == "device_reading" and p.get("ok"):
                seen.add("device_reading")
    if ctx.case:
        if await tx.count(payouts, payouts.c.case_id == ctx.case["id"], payouts.c.status == "sent"):
            seen.add("payout_sent")
        if ctx.case["reservation_id"] and await tx.count(
            reservation_changes,
            reservation_changes.c.reservation_id == ctx.case["reservation_id"],
            reservation_changes.c.undone_at.is_(None),
        ):
            seen.add("stay_changed")
    if need["fault_id"]:
        f = await tx.get(faults, need["fault_id"])
        if f and f["status"] == "closed":
            seen.add("staff_note")
    if need["situation_type"] == "inventory_request":
        from app.db.models import inventory_allocations

        if await tx.count(
            inventory_allocations,
            inventory_allocations.c.need_id == need["id"],
            inventory_allocations.c.status.in_(("fulfilled", "returned")),
        ):
            seen.add("staff_note")
    return seen


async def _waiting_on(tx: Tx, ctx: ToolCtx, need: Row) -> str | None:
    pend = await tx.first(
        tx.select(
            pending_calls,
            pending_calls.c.session_id == ctx.session_id,
            pending_calls.c.resolved_at.is_(None),
        )
    )
    if pend:
        t = await tx.get(tickets, pend["ref_id"])
        if t:
            return (
                "guest"
                if t["owner_type"] == "guest"
                else (
                    "owner"
                    if t["owner_type"] == "property_manager"
                    else f"decision:{t['owner_ref']}"
                )
            )
    link_rows = await tx.all(
        tx.select(
            ticket_links,
            sa.or_(
                sa.and_(
                    ticket_links.c.subject_type == "need", ticket_links.c.subject_id == need["id"]
                ),
                sa.and_(
                    ticket_links.c.subject_type == "case",
                    ticket_links.c.subject_id == need["case_id"],
                ),
            ),
        )
    )
    open_t = await tx.all(
        tx.select(
            tickets,
            tickets.c.id.in_([r["ticket_id"] for r in link_rows] or [0]),
            tickets.c.status.in_(OPEN_TICKET_STATUSES),
        )
    )
    for t in open_t:
        if t["kind"] == "owner_consent" and (t["decision"] or {}).get("quote_update_id"):
            return "owner"
    if open_t:
        t = open_t[0]
        return f"{t['owner_type']}:{t['owner_ref']}"
    if need["fault_id"]:
        f = await tx.get(faults, need["fault_id"])
        if f and f["status"] == "open":
            return f"fault:{f['owner_party'] or f['owner_team']}"
    return None


async def _tell_guest_repair_approved(ctx: ToolCtx, tx: Tx, event: Row, job: Row) -> None:
    from app.db.models import vendors
    from app.replies.brief import Brief, Point
    from app.tickets.decisions import repair_authorized
    from app.tools.guest import send_brief

    quote = (job["brief"] or {}).get("quote") or {}
    if (
        job["case_id"] != ctx.case_id
        or not ctx.reservation_id
        or job["reservation_id"] != ctx.reservation_id
        or job["status"] not in ("offered", "accepted", "blocked")
        or quote.get("update_id") != (event["refs"] or {}).get("quote_update_id")
        or not repair_authorized(job)
    ):
        return
    vendor = await tx.get(vendors, quote["vendor_id"])
    if vendor is None:
        return
    point = Point(
        key="repair_authorized",
        params={"who": vendor["name"]},
        text_en=f"We’ve given {vendor['name']} the go-ahead to fix it.",
        source=f"ticket:{job['id']}",
        need_id=job["need_id"],
    )
    await send_brief(
        ctx,
        tx,
        Brief(kind="update", points=[point], need_ids=[job["need_id"]] if job["need_id"] else []),
        idem_key=f"repair-authorized:{job['id']}:{quote['update_id']}",
    )


async def _ask_after_repair(tx: Tx, ctx: ToolCtx, need: Row) -> None:
    """Request the guest's missing evidence when the assigned repair work is proven."""
    from app.replies.brief import Brief, Point
    from app.tools.guest import send_brief

    if not ctx.case["reservation_id"]:
        return
    brief = Brief(
        kind="update",
        need_ids=[need["id"]],
        points=[
            Point(
                key="repair_work_reported",
                text_en="The technician has reported completing the repair.",
                need_id=need["id"],
                source=f"need:{need['id']}:vendor_done_proven",
            ),
            Point(key="ask_if_solved", text_en="Does everything work for you now?"),
        ],
    )
    await send_brief(
        ctx, tx, brief, idem_key=f"repair-confirmation:{need['id']}:{need['reopened']}"
    )


async def end_of_turn(
    ctx: ToolCtx, budget: Any, *, changed: bool, handover: str | None = None
) -> None:
    """Close what is proven, reply if a reply is owed, and hand over when the turn must.

    ``handover`` names a reason the turn already knows (the guest asked for a person).
    """
    services = ctx.services
    now = ctx.now()
    handover_reason: str | None = None
    async with services.db.tx() as tx:
        if ctx.case:
            case = await tx.get(cases, ctx.case["id"])
            for need in await tx.all(
                tx.select(needs, needs.c.case_id == case["id"], needs.c.status == "open")
            ):
                seen = await _proofs(tx, ctx, need)
                previous = set(need["proof_seen"] or [])
                if (
                    "vendor_done_proven" in seen - previous
                    and "guest_confirms" not in seen
                    and need["situation_type"] == "something_broken"
                    and not ctx.turn_messages
                ):
                    await _ask_after_repair(tx, ctx, need)
                if seen != previous:
                    need = await tx.set(needs, need["id"], proof_seen=sorted(seen))
                proof = Proof.model_validate(need["proof"]) if need["proof"] else None
                if need["fault_id"] and "guest_confirms" in seen:
                    linked = await tx.get(faults, need["fault_id"])
                    if linked and linked["owner_party"] in ("provider", "building_management"):
                        proof = Proof(
                            any_of=["guest_confirms"]
                        )  # not ours to repair: the guest's word closes it
                if proof and proof.satisfied(seen):
                    await tx.set(needs, need["id"], status="met", closed_at=now, waiting_on=None)
                    await playbook_store.count(tx, need["playbook_version_id"], "met")
                    if ctx.rule_ids:
                        from app.rules import store as rule_store

                        await rule_store.record_met(tx, ctx.rule_ids)
                    await tx.insert(
                        precedents,
                        {
                            "need_id": need["id"],
                            "situation_type": need["situation_type"],
                            "unit_id": case["unit_id"],
                            "fault_family": need["hypothesis"],
                            "what_was_done": need["summary"],
                            "outcome": "met: " + ", ".join(sorted(seen)),
                            "at": now,
                        },
                    )
                    services.bus.publish(
                        "need.updated", need["id"], "need met", now, Audience(), case_id=case["id"]
                    )
                    if need["situation_type"] == "default_unknown":
                        from app.playbooks.improve import draft_from_session

                        await draft_from_session(tx, services, need, ctx.session_id)
                    continue
                await _maybe_end_unmet(tx, ctx, case, need)
                waiting = await _waiting_on(tx, ctx, need)
                if waiting != need["waiting_on"]:
                    await tx.set(needs, need["id"], waiting_on=waiting)
            closed = case["status"] == "closed"
            if not closed and not await tx.count(
                needs, needs.c.case_id == case["id"], needs.c.status == "open"
            ):
                closed = await case_service.try_close(tx, services, case["id"])
            if closed:
                await tx.set(agent_sessions, ctx.session_id, stuck_count=0)
            else:
                # Stuck: three turns without progress while the guest is waiting.
                s = await tx.get(agent_sessions, ctx.session_id)
                waited = case["last_guest_message_at"] and (
                    case["last_reply_at"] is None
                    or case["last_reply_at"] < case["last_guest_message_at"]
                )
                if changed or ctx.turn_messages:
                    stuck = 0
                elif waited:
                    stuck = s["stuck_count"] + 1
                else:
                    stuck = s["stuck_count"]
                await tx.set(agent_sessions, ctx.session_id, stuck_count=stuck)
                # A scheduler check that ran long leaves the case with the agent unless
                # the guest is waiting: nobody asked for it, so nobody is let down.
                over_budget = budget.exceeded and (
                    waited or not getattr(budget, "background", False)
                )
                if case["mode"] == "agent" and (stuck >= 3 or over_budget):
                    handover_reason = (
                        "stuck: three turns without progress" if stuck >= 3 else "turn budget spent"
                    )
                if handover and case["mode"] == "agent" and handover_reason is None:
                    handover_reason = handover
                await _schedule_update(tx, ctx, case)
        if ctx.fault:
            await _close_fault_on_proof(tx, ctx)
        await tx.insert(
            decisions,
            {
                "session_id": ctx.session_id,
                "event_id": ctx.event["id"] if ctx.event else None,
                "case_id": ctx.case_id,
                "fault_id": ctx.fault_id,
                "need_id": ctx.need["id"] if ctx.need else None,
                "actor": "agent",
                "decided": f"turn: {budget.used_calls} tool calls",
                "lane": ctx.lane,
                "rule_ids": list(ctx.rule_ids or []),
                "snapshot": ctx.snapshot,
                "snapshot_hash": ctx.snapshot_hash,
                "verdict": "turn",
                "context_items": ctx.context_items,
                "situation_type": ctx.situation_type,
                "at": now,
            },
        )
    # A guest who is owed a reply gets one, through the pipeline.
    # It goes out before the case changes hands: once a person leads, the agent only
    # suggests, and the guest would hear nothing until that person writes.
    if (
        ctx.case
        and ctx.mode == "agent"
        and (services.settings.offline_policy or services.llm.tiers_from(1))
    ):
        await _owed_reply(ctx, handing_over=handover_reason is not None)
    if handover_reason and ctx.case:
        async with services.db.tx() as tx:
            case = await tx.get(cases, ctx.case["id"])
            if case and case["mode"] == "agent":
                await hand_over(tx, services, case, handover_reason)


async def _maybe_end_unmet(tx: Tx, ctx: ToolCtx, case: Row, need: Row) -> None:
    """A need ends unmet when the guest has left and the compensation decision is recorded."""
    rsv = await tx.get(reservations, case["reservation_id"]) if case["reservation_id"] else None
    if not rsv or rsv["lifecycle_state"] not in ("post_checkout", "completed"):
        return
    decided = await tx.first(
        tx.select(
            tickets,
            tickets.c.type == "decision",
            tickets.c.kind == "amount",
            tickets.c.status == "decided",
            tickets.c.case_ids.any(case["id"]),
        )
    )
    if decided and need["situation_type"] != "compensation_request":
        await tx.set(
            needs,
            need["id"],
            status="ended_unmet",
            closed_at=ctx.now(),
            compensation_decision={"ticket_id": decided["id"], "result": decided["result"]},
        )


async def _schedule_update(tx: Tx, ctx: ToolCtx, case: Row) -> None:
    due = case["next_update_due_at"]
    if not due or due <= ctx.now() or case["status"] != "open":
        return
    existing = await tx.first(
        tx.select(
            scheduled_tasks,
            scheduled_tasks.c.case_id == case["id"],
            scheduled_tasks.c.handler == "wake_session",
            scheduled_tasks.c.enabled.is_(True),
            scheduled_tasks.c.params["kind"].astext == "update",
        )
    )
    if existing:
        if existing["next_run_at"] != due:
            await tx.set(
                scheduled_tasks, existing["id"], next_run_at=due, schedule_value=due.isoformat()
            )
        return
    await tx.insert(
        scheduled_tasks,
        {
            "name": f"update due: case {case['id']}",
            "handler": "wake_session",
            "params": {
                "session_id": ctx.session_id,
                "case_id": case["id"],
                "note": "The guest is owed an update now",
                "kind": "update",
            },
            "schedule_kind": "once",
            "schedule_value": due.isoformat(),
            "next_run_at": due,
            "case_id": case["id"],
            "created_by": "agent",
            "max_runs": 1,
            "reason": "next update due",
        },
    )


async def _close_fault_on_proof(tx: Tx, ctx: ToolCtx) -> None:
    f = await tx.get(faults, ctx.fault["id"])
    if not f or f["status"] != "open":
        return
    jobs = await tx.all(tx.select(tickets, tickets.c.fault_id == f["id"], tickets.c.type == "job"))
    if f["family"] == "lock_battery":
        battery = [j for j in jobs if j["proof_type"] == "device_reading"]
        if battery and all(j["status"] == "proven" for j in battery):
            await fault_service.close(
                tx, ctx.services, f["id"], by="device", proof="device_reading"
            )
    elif f["family"] == "double_booking":
        rids = [i["reservation_id"] for i in await fault_service.impacted(tx, f["id"])]
        moved = await tx.count(
            reservation_changes,
            reservation_changes.c.reservation_id.in_(rids or [""]),
            reservation_changes.c.undone_at.is_(None),
        )
        if moved:
            from app.db.models import holds
            from app.gate.coordinator import release

            for h in await tx.all(
                tx.select(holds, holds.c.status == "active", holds.c.for_reservation.in_(rids))
            ):
                await release(tx, ctx.services, h["id"], reason="double booking resolved")
            await fault_service.close(tx, ctx.services, f["id"], by="agent", proof="stay_changed")
    elif (
        f["kind"] == "access_change"
        and f["effective_from"]
        and ctx.now() > f["effective_from"] + timedelta(days=3)
    ):
        await fault_service.close(tx, ctx.services, f["id"], by="agent", proof="staff_note")


async def _owed_reply(ctx: ToolCtx, *, handing_over: bool = False) -> None:
    from app.replies.brief import Brief, Point
    from app.tools.guest import send_brief

    services = ctx.services
    async with services.db.tx() as tx:
        case = await tx.get(cases, ctx.case["id"])
        if not case or case["mode"] != "agent" or not case["reservation_id"]:
            return
        owed = case["last_guest_message_at"] and (
            case["last_reply_at"] is None or case["last_reply_at"] < case["last_guest_message_at"]
        )
        if not owed or ctx.turn_messages:
            return
        # A receipt already went out for this message; it only needs a follow-up when
        # the case now goes to a person, so the guest knows who has it and until when.
        # Also when this turn's real reply was held back for staff.
        if ctx.intake_acknowledged and not handing_over and not ctx.reply_held:
            return
        sent_since = await tx.count(
            messages,
            messages.c.case_id == case["id"],
            messages.c.direction == "out",
            messages.c.category.is_distinct_from(ACKNOWLEDGMENT),
            messages.c.at >= case["last_guest_message_at"],
        )
        if sent_since:
            await tx.set(cases, case["id"], last_reply_at=ctx.now(), first_reply_due_at=None)
            return
        nxt = ctx.now() + timedelta(
            minutes=case_service.update_every(services, case["priority"]) or 60
        )
        points = [
            Point(key="ack", text_en="Thank you for your message."),
            Point(
                key="handover",
                params={"team": "guest team"},
                text_en="A colleague from our guest team is looking at it.",
            ),
            Point(
                key="next_update",
                params={"at": nxt.isoformat()},
                text_en=f"We will update you by {nxt.astimezone(BERLIN):%H:%M} at the latest.",
            ),
        ]
        brief = Brief(
            kind="ack",
            reservation_id=case["reservation_id"],
            points=points[1:] if ctx.intake_acknowledged else points,
            next_update_at=nxt,
        )
        await send_brief(
            ctx,
            tx,
            brief,
            idem_key=f"owed:{case['id']}:{case['last_guest_message_at'].isoformat()}",
        )


__all__ = ["apply_without_model", "end_of_turn", "sa"]
