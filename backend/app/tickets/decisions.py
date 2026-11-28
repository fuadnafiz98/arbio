"""Decision tickets and resuming the tool call that waits for them (plan section 11).

An ``ask`` becomes a ticket of type ``decision`` assigned to the approver the permission
port named. The engine stores a ``pending_calls`` row per waiting session and ends the
turn. When the ticket is decided, the engine asks the permission port whether the
decider was allowed to, then emits ``decision_result`` so each waiting session resumes.
A lower amount than requested is accepted and the remainder becomes a second decision
ticket for the next team.
"""

from datetime import datetime, timedelta
from typing import Any

from app.db.models import pending_calls, tickets
from app.db.session import Row, Tx
from app.events.envelope import internal
from app.events.queue import enqueue
from app.tickets.service import TicketError, add_update, create, transition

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
        return {
            "answer": answer,
            "option_id": body.get("option_id"),
            "how": body.get("how", "dashboard"),
            "quote": body.get("quote"),
        }
    raise DecisionRefused("bad_kind", f"Unknown kind {kind}", 422)


async def decide(
    tx: Tx, services: Any, ticket_id: int, claims: Any, body: dict[str, Any]
) -> dict[str, Any]:
    ticket = await tx.first(tx.select(tickets, tickets.c.id == ticket_id).with_for_update())
    if ticket is None or ticket["type"] != "decision":
        raise DecisionRefused("not_found", "No such decision", 404)
    if ticket["status"] == "decided":
        raise DecisionRefused("already_decided", "Already decided", 409)
    if ticket["status"] in ("expired", "cancelled"):
        raise DecisionRefused("expired", f"Decision is {ticket['status']}", 409)
    kind = ticket["kind"]
    granted = _granted(kind, body, ticket)
    dec = ticket["decision"] or {}
    if kind in ("amount", "conditional") and not claims.step_up:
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
    if kind == "owner_consent" and granted["answer"] == "call_me":
        await add_update(
            tx,
            ticket_id,
            by=claims.sub,
            kind="note",
            body={"answer": "call_me", "note": body.get("note")},
            at=now,
        )
        return {
            "status": "open",
            "note": "A call is not consent in writing; the request stays open",
        }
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
    await add_update(tx, ticket_id, by=claims.sub, kind="change", body={"decided": result}, at=now)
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
    resumes, stale_reason = await resume(tx, services, decided)
    out: dict[str, Any] = {
        "status": "decided",
        "resumes_session_id": resumes[0] if resumes else None,
        "resumes_session_ids": resumes,
        "remainder_ticket_id": second["id"] if second else None,
    }
    if stale_reason:
        out["stale"] = True
        out["reason"] = stale_reason
    return out


async def resume(tx: Tx, services: Any, ticket: Row) -> tuple[list[int], str | None]:
    """Emit one ``decision_result`` per waiting session; re-checks freshness first (section 11)."""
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
        from app.tickets.service import notify_sessions

        await notify_sessions(tx, services, ticket, "decided", by=ticket["decided_by"] or "?")
    return sessions, stale_reason
