"""Decision tickets and resuming the tool call that waits for them.

An ``ask`` becomes a ticket of type ``decision`` assigned to the approver the permission
port named. The engine stores a ``pending_calls`` row per waiting session and ends the
turn. When the ticket is decided, the engine asks the permission port whether the
decider was allowed to, then emits ``decision_result`` so each waiting session resumes.
A lower amount than requested is accepted and the remainder becomes a second decision
ticket for the next team.

Design note: an approval is a ticket with an assigned approver, so it shows on the same
board as other work, and the waiting tool call resumes from its ``pending_calls`` row
when the ticket is decided. The call is checked for freshness again on resume, because
the situation may have changed while it waited; a stale one is not run.
"""

from datetime import UTC, datetime, timedelta
from typing import Any

from app.db.models import OPEN_TICKET_STATUSES, pending_calls, tickets
from app.db.session import Row, Tx
from app.events.envelope import internal
from app.events.queue import enqueue
from app.tickets.service import TicketError, add_update, create, notify_sessions, transition

KINDS = ("choice", "conditional", "amount", "guest_consent", "owner_consent")


async def request(
    tx: Tx,
    services: Any,
    *,
    kind: str,
    title: str,
    approver_type: str,
    approver_ref: str,
    question: str | None = None,
    why: str | None = None,
    options: list[dict[str, Any]] | None = None,
    amount_eur: float | None = None,
    unusual: str | None = None,
    limits: dict[str, Any] | None = None,
    decide_by: datetime | None = None,
    case_ids: list[int] | None = None,
    fault_id: int | None = None,
    need_id: int | None = None,
    reservation_id: str | None = None,
    unit_id: str | None = None,
    property_ids: list[str] | None = None,
    on_shift: list[dict[str, Any]] | None = None,
    next_available_at: str | None = None,
    waiting: list[dict[str, Any]] | None = None,
    extra: dict[str, Any] | None = None,
) -> Row:
    if kind not in KINDS:
        raise ValueError(f"unknown decision kind {kind}")
    decide_by = decide_by or services.now() + timedelta(hours=2)
    decision = {
        "kind": kind,
        "question": question or title,
        "why": why,
        "options": options or [],
        "amount_eur": amount_eur,
        "unusual": unusual,
        "limits": limits or {},
        "decide_by": decide_by.isoformat(),
        "on_shift": on_shift or [],
        "next_available_at": next_available_at,
        "property_ids": property_ids or [],
        "reservation_id": reservation_id,
        **(extra or {}),
    }
    row, _ = await create(
        tx,
        services,
        type="decision",
        kind=kind,
        title=title,
        owner_type=approver_type,
        owner_ref=approver_ref,
        case_id=(case_ids or [None])[0],
        case_ids=case_ids or [],
        fault_id=fault_id,
        need_id=need_id,
        unit_id=unit_id,
        reservation_id=reservation_id,
        decision=decision,
        decide_by=decide_by,
        due_at=decide_by,
    )
    for w in waiting or []:
        await tx.insert(
            pending_calls,
            {
                "session_id": w["session_id"],
                "tool_call_seq": w.get("seq"),
                "tool": w["tool"],
                "args": w.get("args") or {},
                "idem_key": w.get("idem_key"),
                "waiting_for": "decision",
                "ref_id": row["id"],
                "decision_id": w.get("decision_id"),
                "created_at": services.now(),
            },
        )
    return row


async def add_waiting(
    tx: Tx,
    services: Any,
    ticket_id: int,
    session_id: int,
    *,
    tool: str,
    args: dict[str, Any],
    idem_key: str | None,
) -> None:
    """A second session waits for the same joint decision."""
    await tx.insert(
        pending_calls,
        {
            "session_id": session_id,
            "tool": tool,
            "args": args,
            "idem_key": idem_key,
            "waiting_for": "decision",
            "ref_id": ticket_id,
            "created_at": services.now(),
        },
    )


class DecisionRefused(TicketError):
    def __init__(self, code: str, message: str, status: int = 403, details: dict | None = None):
        super().__init__(code, message, status)
        self.details = details or {}


def repair_authorized(job: Row) -> bool:
    brief = job["brief"] or {}
    quote = brief.get("quote") or {}
    if job["kind"] != "quote_request" and not brief.get("quote_required") and not quote:
        return True
    return (
        quote.get("status") == "approved"
        and job["owner_type"] == "vendor"
        and job["owner_ref"] == str(quote.get("vendor_id"))
        and job["budget_ceiling_eur"] is not None
        and job["cost_estimate_eur"] is not None
        and job["budget_ceiling_eur"] >= job["cost_estimate_eur"]
    )


async def entry_waits_for_repair_quote(
    tx: Tx, need: Row | None, *, ticket_id: int | None = None
) -> bool:
    if ticket_id is not None:
        job = await tx.get(tickets, ticket_id)
        jobs = [job] if job else []
    elif need and need["situation_type"] == "something_broken":
        from app.tickets.proof import jobs_for_need

        jobs = await jobs_for_need(tx, need)
    else:
        return False
    return any(job["status"] in OPEN_TICKET_STATUSES and not repair_authorized(job) for job in jobs)


async def _apply_repair_quote(
    tx: Tx, services: Any, ticket: Row, job: Row | None, result: dict[str, Any], by: str
) -> None:
    from app.routing.leak import LEAK_ASSESSMENT

    terms = ticket["decision"]
    brief = (job["brief"] or {}) if job else {}
    quote = brief.get("quote") or {}
    if (
        not job
        or job["type"] != "job"
        or job["status"] != "on_hold"
        or job["owner_type"] != "vendor"
        or job["owner_ref"] != str(terms["vendor_id"])
        or job["unit_id"] != ticket["unit_id"]
        or job["need_id"] != ticket["need_id"]
        or job["fault_id"] != ticket["fault_id"]
        or quote.get("status") != "pending"
        or quote.get("update_id") != terms["quote_update_id"]
        or quote.get("decision_ticket_id") != ticket["id"]
        or float(job["cost_estimate_eur"] or 0) != terms["amount_eur"]
    ):
        raise DecisionRefused("stale_quote", "This quote is no longer current for the job", 409)

    if ticket["kind"] == "owner_consent":
        approved = result["answer"] == "yes"
        authorization = "owner_consent"
    else:
        option = result.get("option_id")
        if option not in ("go_ahead", "stop"):
            raise DecisionRefused("missing_choice", "Select a quote decision option", 422)
        approved = option == "go_ahead"
        authorization = "property_management"

    status = quote["resume_status"] if approved else "cancelled"
    outcome = "quote_approved" if approved else "quote_declined"
    quote = {
        **quote,
        "status": "approved" if approved else "declined",
        "authorization": authorization if approved else None,
    }
    title = job["title"]
    if approved and job["kind"] == LEAK_ASSESSMENT:
        title = "Repair the active water leak"
        brief = {**brief, "notes": terms["quote_scope"]}
    job = await transition(
        tx,
        services,
        job,
        status,
        by=by,
        title=title,
        brief={**brief, "quote": quote},
        budget_ceiling_eur=job["cost_estimate_eur"] if approved else job["budget_ceiling_eur"],
    )
    update = {
        "outcome": outcome,
        "decision_ticket_id": ticket["id"],
        "quote_update_id": quote["update_id"],
        "cost_estimate_eur": terms["amount_eur"],
    }
    await add_update(tx, job["id"], by=by, kind="change", body=update, at=services.now())
    await notify_sessions(tx, services, job, outcome, by=by, extra=update)


def matches_repair_entry(job: Row, request: Row) -> bool:
    """Bind guest consent to the vendor, quote and visit on the current job."""
    terms = request["decision"] or {}
    brief = job["brief"] or {}
    quote = brief.get("quote") or {}
    planned = job["planned_at"]
    return (
        request["kind"] == "guest_consent"
        and request["owner_type"] == "guest"
        and request["owner_ref"] == request["reservation_id"]
        and terms.get("consent_kind") == "entry"
        and terms.get("for_ticket_id") == job["id"]
        and request["id"] == brief.get("entry_consent_id")
        and request["unit_id"] == job["unit_id"]
        and (not job["reservation_id"] or request["reservation_id"] == job["reservation_id"])
        and job["owner_type"] == "vendor"
        and str(terms.get("vendor_id")) == job["owner_ref"]
        and terms.get("repair_quote_update_id") == quote.get("update_id")
        and planned is not None
        and terms.get("visit_at") == planned.astimezone(UTC).isoformat()
    )


async def _publish_entry_answer(
    tx: Tx, services: Any, request: Row, job: Row, granted: dict[str, Any], by: str
) -> None:
    outcome = "entry_granted" if granted["answer"] == "yes" else "entry_declined"
    job = await transition(tx, services, job, job["status"], by=by)
    update = {"outcome": outcome, "consent_ticket_id": request["id"]}
    await add_update(tx, job["id"], by=by, kind="change", body=update, at=services.now())
    await notify_sessions(tx, services, job, outcome, by=by, extra=update)


def _granted(kind: str, body: dict[str, Any], ticket: Row) -> dict[str, Any]:
    options = {o["id"]: o for o in (ticket["decision"] or {}).get("options", [])}
    if kind == "choice":
        if body.get("option_id"):
            if body["option_id"] not in options:
                raise DecisionRefused("unknown_option", "No such option", 422)
            opt = options[body["option_id"]]
            return {"option_id": body["option_id"], "amount_eur": opt.get("amount_eur")}
        if body.get("custom_text"):
            return {"custom_text": body["custom_text"]}
        raise DecisionRefused("missing_choice", "Give option_id or custom_text", 422)
    if kind == "conditional":
        if "approve" not in body:
            raise DecisionRefused("missing_approve", "Give approve", 422)
        return {
            "approve": bool(body["approve"]),
            "condition": body.get("condition"),
            "ceiling_eur": body.get("ceiling_eur"),
        }
    if kind == "amount":
        if body.get("amount_eur") is None:
            raise DecisionRefused("missing_amount", "Give amount_eur", 422)
        return {"amount_eur": float(body["amount_eur"])}
    if kind == "guest_consent":
        if body.get("answer") not in ("yes", "no"):
            raise DecisionRefused("bad_answer", "answer is yes or no", 422)
        return {"answer": body["answer"], "option_id": body.get("option_id")}
    if kind == "owner_consent":
        answer = body.get("answer") or ("yes" if body.get("how") == "call" else None)
        if answer not in ("yes", "no", "call_me"):
            raise DecisionRefused("bad_answer", "answer is yes, no or call_me", 422)
        out_consent: dict[str, Any] = {
            "answer": answer,
            "option_id": body.get("option_id"),
            "how": body.get("how", "dashboard"),
            "quote": body.get("quote"),
        }
        if body.get("approved_quantity") is not None:
            out_consent["approved_quantity"] = int(body["approved_quantity"])
        return out_consent
    raise DecisionRefused("bad_kind", f"Unknown kind {kind}", 422)


async def decide(
    tx: Tx, services: Any, ticket_id: int, claims: Any, body: dict[str, Any]
) -> dict[str, Any]:
    initial = await tx.get(tickets, ticket_id)
    quote_terms = (initial["decision"] or {}) if initial and initial["type"] == "decision" else {}
    is_quote = "quote_update_id" in quote_terms
    is_entry = "repair_quote_update_id" in quote_terms
    job = None
    if is_quote or is_entry:
        # Vendor updates take the job lock before replacing its pending requests.
        job = await tx.first(
            tx.select(tickets, tickets.c.id == quote_terms["for_ticket_id"]).with_for_update()
        )
    ticket = await tx.first(tx.select(tickets, tickets.c.id == ticket_id).with_for_update())
    if ticket is None or ticket["type"] != "decision":
        raise DecisionRefused("not_found", "No such decision", 404)
    if ticket["status"] == "decided":
        raise DecisionRefused("already_decided", "Already decided", 409)
    if ticket["status"] in ("expired", "cancelled"):
        raise DecisionRefused("expired", f"Decision is {ticket['status']}", 409)
    kind = ticket["kind"]
    if is_entry:
        if (
            job is None
            or job["status"] not in ("accepted", "blocked")
            or not repair_authorized(job)
            or not matches_repair_entry(job, ticket)
        ):
            raise DecisionRefused("stale_visit", "The visit is no longer current", 409)
        if ticket["decide_by"] and services.now() >= ticket["decide_by"]:
            raise DecisionRefused("expired", "The proposed visit has passed", 409)
    if (
        is_quote
        and kind == "owner_consent"
        and (claims.role != "property_manager" or claims.sub != ticket["owner_ref"])
    ):
        raise DecisionRefused("not_the_owner", "Only the named owner can decide this quote")
    granted = _granted(kind, body, ticket)
    dec = ticket["decision"] or {}
    requires_step_up = (
        kind in ("amount", "conditional")
        or (is_quote and kind == "choice")
        or (kind == "owner_consent" and dec.get("amount_eur") and granted["answer"] != "call_me")
    )
    if requires_step_up and not claims.step_up:
        raise DecisionRefused("step_up_required", "A second factor is needed for money decisions")
    # Whether this decider's team may grant it is the permission port's answer.
    context = {
        "kind": kind,
        "approver_ref": ticket["owner_ref"],
        "reservation_id": ticket["reservation_id"] or dec.get("reservation_id"),
        "property_id": (dec.get("property_ids") or [None])[0],
        "amount_eur": dec.get("amount_eur"),
    }
    now = services.now()
    remainder = None
    answer = await services.permission.check_decider(
        claims.as_decider(), f"ticket:decide:{kind}", context, granted, claims.step_up
    )
    if not answer.valid:
        if answer.reason == "above_limit" and kind == "amount":
            raise DecisionRefused(
                "above_limit",
                "Above your limit",
                details={"your_limit_eur": answer.limit_eur},
            )
        if answer.reason == "step_up_required":
            raise DecisionRefused("step_up_required", "A second factor is needed")
        raise DecisionRefused(answer.reason or "wrong_team", "You may not decide this")
    if kind == "owner_consent" and granted["answer"] == "call_me":
        await add_update(
            tx,
            ticket_id,
            by=claims.sub,
            kind="note",
            body={"answer": "call_me", "note": body.get("note")},
            at=now,
        )
        await transition(tx, services, ticket, ticket["status"], by=claims.sub)
        return {
            "status": "open",
            "note": "A call is not consent in writing; the request stays open",
        }
    if (
        kind == "amount"
        and dec.get("amount_eur")
        and granted["amount_eur"] < float(dec["amount_eur"])
    ):
        remainder = round(float(dec["amount_eur"]) - granted["amount_eur"], 2)
    result = {**granted, "reason": body.get("reason"), "note": body.get("note")}
    decided = await transition(
        tx,
        services,
        ticket,
        "decided",
        by=claims.sub,
        result=result,
        decided_by=claims.sub,
        decided_at=now,
    )
    audit = {"decided": result}
    if ticket["owner_type"] == "team":
        audit["decider"] = {
            "sub": claims.sub,
            "role": claims.role,
            "team": claims.team,
            "step_up": claims.step_up,
        }
    await add_update(tx, ticket_id, by=claims.sub, kind="change", body=audit, at=now)
    if is_quote:
        await _apply_repair_quote(tx, services, decided, job, result, claims.sub)
    if is_entry:
        await _publish_entry_answer(tx, services, decided, job, granted, claims.sub)
    # If an owner declined an extra-inventory approval, release the held stock immediately.
    if kind == "owner_consent" and granted["answer"] == "no" and dec.get("allocation_id"):
        from app.inventory import service as inv_service

        await inv_service.release_for_decision(
            tx,
            ticket_id,
            new_status="rejected",
            reason=body.get("note") or "declined by property owner",
            now=now,
        )
    second = None
    if remainder and body.get("escalate_remainder", True):
        nxt = getattr(services.permission, "next_team", lambda t: None)(ticket["owner_ref"])
        if nxt:
            second = await request(
                tx,
                services,
                kind="amount",
                title=f"{ticket['title']} (remainder)",
                approver_type="team",
                approver_ref=nxt,
                question=f"{remainder} EUR above what {ticket['owner_ref']} granted",
                why=dec.get("why"),
                amount_eur=remainder,
                unusual=dec.get("unusual"),
                decide_by=now + timedelta(days=2),
                case_ids=ticket["case_ids"],
                fault_id=ticket["fault_id"],
                need_id=ticket["need_id"],
                reservation_id=ticket["reservation_id"],
                extra={
                    "part_of": ticket_id,
                    "basis": dec.get("basis"),
                    "review_threat": dec.get("review_threat"),
                },
            )
    resumes, stale_reason = (
        ([], None) if is_quote or is_entry else await resume(tx, services, decided)
    )
    out: dict[str, Any] = {
        "status": "decided",
        "resumes_session_id": resumes[0] if resumes else None,
        "resumes_session_ids": resumes,
        "remainder_ticket_id": second["id"] if second else None,
    }
    if stale_reason:
        out["stale"] = True
        out["reason"] = stale_reason
    if is_quote or is_entry:
        out["job_id"] = quote_terms["for_ticket_id"]
    return out


async def resume(tx: Tx, services: Any, ticket: Row) -> tuple[list[int], str | None]:
    """Emit one ``decision_result`` per waiting session; re-checks freshness first."""
    from app.gate import gate

    rows = await tx.all(
        tx.select(
            pending_calls,
            pending_calls.c.ref_id == ticket["id"],
            pending_calls.c.resolved_at.is_(None),
        )
    )
    now = services.now()
    sessions: list[int] = []
    stale_reason: str | None = None
    for p in rows:
        args, refusal = gate.option_args(ticket, dict(p["args"] or {}))
        stale: str | None = None
        if args is not None and p["tool"] != "wait":
            stale = await gate.check_resume_freshness(tx, services, p["tool"], args, ticket)
        if stale:
            stale_reason = stale
            if p["tool"] == "request_extra_inventory":
                from app.inventory import service as inv_service

                await inv_service.release_for_decision(
                    tx, ticket["id"], new_status="expired", reason=stale, now=now
                )
            await tx.set(
                pending_calls,
                p["id"],
                resolved_at=now,
                outcome={**(ticket["result"] or {}), "stale": True, "reason": stale},
            )
            await add_update(
                tx,
                ticket["id"],
                by="engine",
                kind="note",
                body={"stale": True, "reason": stale},
                at=now,
            )
            await enqueue(
                tx,
                services,
                internal(
                    "decision_result",
                    now,
                    {
                        "ticket_id": ticket["id"],
                        "session_id": p["session_id"],
                        "pending_call_id": p["id"],
                        "kind": ticket["kind"],
                        "stale": True,
                        "stale_reason": stale,
                    },
                    f"Decision {ticket['id']} was answered but is stale ({stale}); re-plan.",
                    dedupe=f"decision:{ticket['id']}:{p['id']}:stale",
                ),
            )
            sessions.append(p["session_id"])
            continue
        await tx.set(pending_calls, p["id"], resolved_at=now, outcome=ticket["result"])
        await enqueue(
            tx,
            services,
            internal(
                "decision_result",
                now,
                {
                    "ticket_id": ticket["id"],
                    "session_id": p["session_id"],
                    "pending_call_id": p["id"],
                    "kind": ticket["kind"],
                },
                f"Decision {ticket['id']} ({ticket['title']}): {ticket['result']}",
                dedupe=f"decision:{ticket['id']}:{p['id']}",
            ),
        )
        sessions.append(p["session_id"])
    if not rows:
        # Nobody waits on a tool call; still tell the linked sessions.
        await notify_sessions(tx, services, ticket, "decided", by=ticket["decided_by"] or "?")
    return sessions, stale_reason
