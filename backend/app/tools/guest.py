"""Guest tools (plan section 10).

A message is never the agent's raw text: ``message_guest`` takes a brief and the reply
pipeline writes and checks the text. A message is stored and shown in the recipient's
dashboard, then handed to the notification port. Consent is a decision ticket for the
guest; ``then`` names the call that waits for the guest's yes.
"""

from datetime import datetime, timedelta
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.db.models import cases, decisions, reservations, units
from app.db.session import Row, Tx
from app.ingest import credentials as vault_store
from app.ingest.redact import ATTRIBUTES, make_handle
from app.replies.brief import Brief, Point
from app.tools.registry import ToolCtx, ToolError, registry


async def _case_for(ctx: ToolCtx, tx: Tx, reservation_id: str | None) -> Row | None:
    if ctx.case and (not reservation_id or reservation_id == ctx.case["reservation_id"]):
        return ctx.case
    if reservation_id and ctx.fault:
        from app.db.models import impacts

        imp = await tx.first(
            tx.select(
                impacts,
                impacts.c.fault_id == ctx.fault["id"],
                impacts.c.reservation_id == reservation_id,
            )
        )
        if not imp:
            raise ToolError("This fault may only write to the stays it affects")
        if imp["case_id"]:
            return await tx.get(cases, imp["case_id"])
        from app.cases.service import ensure_case

        case, _ = await ensure_case(tx, ctx.services, reservation_id=reservation_id)
        return case
    if reservation_id and ctx.case and reservation_id != ctx.case["reservation_id"]:
        raise ToolError("A case may only write to its own guest")
    return ctx.case


async def _fill(tx: Tx, brief: Brief, case: Row | None) -> Brief:
    rid = brief.reservation_id or (case["reservation_id"] if case else None)
    if not rid:
        raise ToolError("No guest to write to")
    rsv = await tx.get(reservations, rid)
    if rsv is None:
        raise ToolError("Unknown reservation")
    update: dict[str, Any] = {"reservation_id": rid}
    if not brief.first_name:
        update["first_name"] = rsv["guest_first_name"]
    if brief.language == "en":
        # The language the guest writes in, else the one on the booking.
        written = case["language"] if case else None
        lang = written or rsv["language"]
        if lang and lang != "en":
            update["language"] = lang
    return brief.model_copy(update=update)


async def send_brief(ctx: ToolCtx, tx: Tx, brief: Brief, *, idem_key: str) -> dict[str, Any]:
    from app.operating_lessons.guest_reply import ground_lock_update
    from app.replies.pipeline import run_pipeline

    case = await _case_for(ctx, tx, brief.reservation_id)
    brief = await ground_lock_update(tx, case, await _fill(tx, brief, case))
    result = await run_pipeline(
        tx,
        ctx.services,
        case=case,
        brief=brief,
        mode=ctx.mode,
        idem_key=idem_key,
        session_id=ctx.session_id,
        event_id=ctx.event["id"] if ctx.event else None,
    )
    if result.get("message_id"):
        ctx.turn_messages.append(result["message_id"])
    if result.get("status") == "sent" and brief.promises and case:
        from app.db.models import promises

        for p in brief.promises:
            await tx.insert(
                promises,
                {
                    "case_id": case["id"],
                    "reservation_id": brief.reservation_id,
                    "to_whom": "guest",
                    "text": p.text,
                    "due_at": p.due_at,
                    "made_by": "agent",
                    "source_ref": f"message:{result.get('message_id')}",
                },
            )
    return {
        k: v
        for k, v in result.items()
        if k in ("status", "draft_id", "message_id", "assist_item_id", "checks", "text")
    }


class MessageGuest(BaseModel):
    brief: Brief


@registry.register(
    "message_guest",
    MessageGuest,
    description=(
        "Reply to the guest. Give a brief (points with keys from the phrase list, facts with "
        "their status, promises with clock times, what must not be said); the reply pipeline "
        "writes, checks and sends it. One reply per guest message."
    ),
    group="guest",
)
async def message_guest(ctx: ToolCtx, tx: Tx, args: MessageGuest) -> dict[str, Any]:
    if ctx.staged_reply is not None and args.brief.audience == "guest":
        ctx.staged_reply.add_brief(args.brief)
        return {"status": "staged", "points": len(args.brief.points)}
    return await send_brief(ctx, tx, args.brief, idem_key=ctx.idem_key("message_guest", args))


class AskClarifying(BaseModel):
    question: str
    why: str
    need_id: int | None = None


@registry.register(
    "ask_clarifying_question",
    AskClarifying,
    description="Ask the guest one question, only when the answer changes the plan. At most two per need.",
    group="guest",
)
async def ask_clarifying_question(ctx: ToolCtx, tx: Tx, args: AskClarifying) -> dict[str, Any]:
    need_id = args.need_id or (ctx.need["id"] if ctx.need else None)
    if need_id:
        asked = await tx.count(
            decisions,
            decisions.c.need_id == need_id,
            decisions.c.tool == "ask_clarifying_question",
            decisions.c.verdict == "done",
        )
        if asked >= 2:
            raise ToolError("Two questions were already asked for this need")
    brief = Brief(
        kind="question",
        need_ids=[need_id] if need_id else [],
        points=[
            Point(
                key="clarify",
                params={"question": args.question},
                text_en=args.question,
                need_id=need_id,
            )
        ],
    )
    return await send_brief(ctx, tx, brief, idem_key=ctx.idem_key("ask_clarifying_question", args))


class Then(BaseModel):
    tool: str
    args: dict[str, Any] = {}


class ConsentOption(BaseModel):
    id: str
    label: str
    args: dict[str, Any] = Field(
        default_factory=dict, description="Arguments this option sets on the waiting call"
    )
    amount_eur: float | None = None


class AskConsent(BaseModel):
    kind: Literal["entry", "move", "cancel"]
    question: str = Field(
        description="One plain question for the guest, in English; it is translated"
    )
    reservation_id: str | None = None
    why: str | None = None
    options: list[ConsentOption] = Field(
        default_factory=list,
        description="For a move decided by staff first: one option per possible move",
    )
    then: Then | None = Field(None, description="The call that runs when the guest says yes")
    decide_by_minutes: int = 120
    decision_ticket_id: int | None = None
    send_message: bool = Field(
        True, description="False when the question is part of the main reply's brief"
    )


async def _consent_permission(
    ctx: ToolCtx, tx: Tx, args: AskConsent
) -> tuple[dict[str, Any], dict[str, Any]]:
    return {}, {"kind": args.kind, "decision_ticket_id": args.decision_ticket_id}


async def _consent_decision(ctx: ToolCtx, tx: Tx, args: AskConsent, answer: Any) -> dict[str, Any]:
    opts = [
        {
            "id": o.id,
            "label": o.label,
            "args": {**o.args, "chosen_option": o.id},
            "amount_eur": o.amount_eur,
        }
        for o in args.options
    ] or [{"id": "approve", "label": "Yes, ask the guest"}, {"id": "reject", "label": "No"}]
    if args.options:
        opts.append({"id": "reject", "label": "None of these"})
    return {
        "kind": "choice",
        "title": f"{'Move' if args.kind == 'move' else 'Cancel'}: which option do we offer the guest?",
        "question": args.why or args.question,
        "options": opts,
        "unusual": args.why,
    }


@registry.register(
    "ask_guest_consent",
    AskConsent,
    description=(
        "Ask the guest for consent to enter the flat, to move or to cancel. Silence is never a "
        "yes. A move or a cancellation first needs a staff decision on which option to offer; "
        "`then` is the call that runs on the guest's yes."
    ),
    group="guest",
    permission=_consent_permission,
    decision=_consent_decision,
)
async def ask_guest_consent(ctx: ToolCtx, tx: Tx, args: AskConsent) -> dict[str, Any]:
    from app.tickets import decisions as decision_tickets

    rid = args.reservation_id or (ctx.case["reservation_id"] if ctx.case else None)
    case = await _case_for(ctx, tx, rid)
    if not rid or case is None:
        raise ToolError("No guest to ask")
    now = ctx.now()
    waiting = []
    if args.then:
        waiting.append(
            {
                "session_id": ctx.session_id,
                "tool": args.then.tool,
                "args": {**args.then.args, "decision_ticket_id": args.decision_ticket_id}
                if args.decision_ticket_id
                else args.then.args,
                "idem_key": None,
            }
        )
    ticket = await decision_tickets.request(
        tx,
        ctx.services,
        kind="guest_consent",
        title={
            "entry": "May we enter your flat?",
            "move": "Are you happy to move?",
            "cancel": "Cancel your stay?",
        }[args.kind],
        approver_type="guest",
        approver_ref=rid,
        question=args.question,
        why=args.why,
        options=[{"id": "yes", "label": "Yes"}, {"id": "no", "label": "No"}],
        decide_by=now + timedelta(minutes=args.decide_by_minutes),
        case_ids=[case["id"]],
        fault_id=ctx.fault_id,
        need_id=ctx.need["id"] if ctx.need else None,
        reservation_id=rid,
        unit_id=case["unit_id"],
        waiting=waiting,
        extra={
            "consent_kind": args.kind,
            "then": args.then.model_dump() if args.then else None,
            "after_decision": args.decision_ticket_id,
        },
    )
    if not args.send_message:
        return {"consent_ticket_id": ticket["id"], "message": "in the main reply"}
    brief = Brief(
        kind="consent",
        reservation_id=rid,
        need_ids=[ctx.need["id"]] if ctx.need else [],
        points=[
            Point(
                key="consent_request",
                params={"question": args.question},
                text_en=args.question,
                need_id=ctx.need["id"] if ctx.need else None,
            ),
        ],
    )
    sent = await send_brief(ctx, tx, brief, idem_key=f"consent:{ticket['id']}")
    return {"consent_ticket_id": ticket["id"], "message": sent.get("status")}


class SendCredential(BaseModel):
    kind: Literal["door_code", "backup_key", "key_box", "building_code", "wifi", "pickup_code"]
    reservation_id: str | None = None
    channel: Literal["written", "voice"] = "written"
    note: str | None = None


@registry.register(
    "send_credential",
    SendCredential,
    description=(
        "Send a code to the verified guest through the written channel, as a handle that is "
        "resolved only at delivery. Refused when the guest is not verified or the stored value "
        "is conflicting."
    ),
    group="guest",
)
async def send_credential(ctx: ToolCtx, tx: Tx, args: SendCredential) -> dict[str, Any]:
    rid = args.reservation_id or (ctx.case["reservation_id"] if ctx.case else None)
    rsv = await tx.get(reservations, rid) if rid else None
    if not rsv:
        raise ToolError("No stay")
    unit = await tx.get(units, rsv["unit_id"])
    scope = {
        "door_code": rid,
        "pickup_code": rid,
        "building_code": unit["property_id"] if unit else None,
    }.get(args.kind, rsv["unit_id"])
    handle = make_handle(scope or rsv["unit_id"], args.kind)
    at = max(ctx.now(), _arrival(rsv))
    state = await vault_store.state(tx, handle, at)
    if state == "conflicting":
        raise ToolError(
            f"The {ATTRIBUTES.get(args.kind, args.kind)} is conflicting; do not guess: send a person"
        )
    if state == "missing":
        raise ToolError(f"No {args.kind} on record for this stay")
    location = None
    if unit and args.kind in ("backup_key", "key_box"):
        for step in (unit["raw"].get("accessInfo") or {}).get("checkInSteps") or []:
            if (step.get("lock") or {}).get("storageType") == "keybox":
                location = " ".join(
                    m.get("instructions") or "" for m in step.get("accessMethods") or []
                )
    need_id = ctx.need["id"] if ctx.need else None
    points = [
        Point(
            key="credential",
            params={"kind": args.kind.replace("_", " "), "handle": handle, "location": location},
            text_en=f"Your {args.kind.replace('_', ' ')}: {handle}",
            need_id=need_id,
        )
    ]
    ssid = (
        ((unit["raw"].get("profile") or {}).get("wifiDetails") or {}).get("ssid") if unit else None
    )
    if args.kind == "wifi" and ssid:
        points.append(
            Point(
                key="fact_answer",
                params={"label": "Network", "value": ssid},
                text_en=f"Network: {ssid}",
                need_id=need_id,
            )
        )
    points.append(Point(key="ask_if_solved", text_en="Please let us know if it works."))
    brief = Brief(
        kind="answer", reservation_id=rid, need_ids=[need_id] if need_id else [], points=points
    )
    sent = await send_brief(ctx, tx, brief, idem_key=ctx.idem_key("send_credential", args))
    return {"handle": handle, "state": state, **sent}


def _arrival(rsv: Row) -> datetime:
    from datetime import time

    from app.timeutil import combine_local

    return combine_local(
        rsv["arrival_date"],
        time.fromisoformat(rsv["check_in_time"] or "15:00"),
    )
