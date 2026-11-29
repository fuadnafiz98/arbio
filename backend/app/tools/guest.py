"""Guest tools (plan section 10).

A message is never the agent's raw text: ``message_guest`` takes a brief and the reply
pipeline writes and checks the text. A message is stored and shown in the recipient's
dashboard, then handed to the notification port. Consent is a decision ticket for the
guest; ``then`` names the call that waits for the guest's yes.
"""

import re
from datetime import datetime, time, timedelta
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.db.models import cases, decisions, reservations, units
from app.db.session import Row, Tx
from app.ingest import credentials as vault_store
from app.ingest.redact import ATTRIBUTES, make_handle
from app.replies.brief import Brief, BriefPromise, Point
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
    # The stay's own check-in and check-out times are always the guest's to hear.
    stay_times = [t for t in (rsv["check_in_time"], rsv["check_out_time"]) if t]
    if missing := [t for t in stay_times if t not in brief.allowed_values]:
        update["allowed_values"] = [*brief.allowed_values, *missing]
    if not brief.first_name:
        update["first_name"] = rsv["guest_first_name"]
    written = case["language"] if case else None
    if brief.audience == "guest":
        # Code decides the guest's language: the one they write in, else the booking's.
        update["language"] = (written or rsv["language"] or "en")[:2].lower()
    elif brief.language == "en":
        lang = written or rsv["language"]
        if lang and lang != "en":
            update["language"] = lang
    return brief.model_copy(update=update)


def _disputed_source(source: str | None, view: Any) -> dict[str, Any] | None:
    """The disputed predicate a point's source rests on, if any."""
    if not source:
        return None
    for m in re.finditer(r"fact:\s*(\d+)", source):
        if int(m.group(1)) in view.disputed:
            return view.disputed[int(m.group(1))]
    return next((info for ref, info in view.evidence.items() if ref in source), None)


async def _guard_brief(ctx: ToolCtx, tx: Tx, brief: Brief, case: Row | None) -> Brief:
    """Backstop for facts the agent may not state.

    A point resting on a disputed fact becomes "we are finding out" with a clock time
    and a promise. Values withheld until an extra is paid go to must_not_say, which a
    blocking check enforces.
    """
    from app.facts.store import view_for_stay
    from app.replies.checks import NON_FACT_KEYS

    view, _ = await view_for_stay(
        tx, unit_id=case["unit_id"] if case else None, reservation_id=brief.reservation_id
    )
    update: dict[str, Any] = {}
    if view.withheld:
        update["must_not_say"] = list(dict.fromkeys(brief.must_not_say + view.withheld))
    if view.disputed or view.evidence:
        by = ctx.now() + timedelta(minutes=ctx.services.settings.disputed_answer_minutes)
        points: list[Point] = []
        promises = list(brief.promises)
        replaced: set[str] = set()
        for p in brief.points:
            info = None
            if p.key not in NON_FACT_KEYS and p.key != "credential":
                info = _disputed_source(p.source, view)
            if info is None:
                points.append(p)
                continue
            if info["predicate"] in replaced:
                continue
            replaced.add(info["predicate"])
            topic = info["predicate"].split(".")[-1].replace("_", " ")
            points.append(
                Point(
                    key="unknown_finding_out",
                    params={"topic": topic, "by": by.isoformat()},
                    text_en=f"We are finding out about {topic} and will tell you by then.",
                    need_id=p.need_id,
                    fact_status="unknown",
                )
            )
            promises.append(BriefPromise(text=f"Tell the guest about {topic}", due_at=by))
        if replaced:
            nxt = brief.next_update_at
            update.update(
                points=points,
                promises=promises,
                next_update_at=min(nxt, by) if nxt else by,
            )
    return brief.model_copy(update=update) if update else brief


def _claimed_times(brief: Brief) -> set[str]:
    """Local HH:MM of every time an unconfirmed point claims."""
    from app.replies.checks import (
        NON_CLAIM_PARAMS,
        NON_FACT_KEYS,
        local_hhmm,
        parse_iso,
        parse_times,
    )

    out: set[str] = set()
    for p in brief.points:
        if p.fact_status == "confirmed" or p.key in NON_FACT_KEYS:
            continue
        for k, v in p.params.items():
            if k in NON_CLAIM_PARAMS:
                continue
            for one in v if isinstance(v, list) else [v]:
                got = parse_iso(one)
                if isinstance(got, datetime):
                    out.add(local_hhmm(got))
                elif got is None:
                    out |= parse_times(one)
    return out


def _align_next_update(brief: Brief, now: datetime) -> Brief:
    """Move the next update off a time an unconfirmed point claims.

    "We will update you by 16:00" next to "the work should end around 16:00" reads as
    stating the claimed time as true, which a blocking check refuses.
    """
    from app.replies.checks import local_hhmm, parse_iso, parse_times
    from app.timeutil import combine_local, to_local

    nxt = brief.next_update_at
    if nxt is None:
        for p in brief.points:
            if p.key != "next_update" or not p.params.get("at"):
                continue
            got = parse_iso(p.params["at"])
            if isinstance(got, datetime):
                nxt = got
            elif got is None and len(times := parse_times(p.params["at"])) == 1:
                # Text such as "15:00 today": that clock time today.
                hh, mm = (int(x) for x in next(iter(times)).split(":"))
                nxt = combine_local(to_local(now).date(), time(hh, mm))
            break
    if nxt is None:
        return brief
    claimed = _claimed_times(brief)
    start = nxt
    for _ in range(4):
        if local_hhmm(nxt) not in claimed:
            break
        nxt += timedelta(minutes=15)
    if nxt == start:
        return brief
    at = to_local(nxt).isoformat()
    points = [
        p.model_copy(update={"params": {**p.params, "at": at}}) if p.key == "next_update" else p
        for p in brief.points
    ]
    promises = [
        pr.model_copy(update={"due_at": nxt}) if local_hhmm(pr.due_at) in claimed else pr
        for pr in brief.promises
    ]
    return brief.model_copy(update={"next_update_at": nxt, "points": points, "promises": promises})


async def _keep_answered_promises(tx: Tx, brief: Brief, case: Row, now: datetime) -> None:
    """A confirmed answer keeps the promise an earlier "we are finding out" made."""
    from app.db.models import promises, reply_drafts

    answered = {
        p.need_id
        for p in brief.points
        if p.key == "fact_answer" and p.fact_status == "confirmed" and p.need_id is not None
    }
    if not answered:
        return
    due: set[datetime] = set()
    for row in await tx.all(
        tx.select(
            reply_drafts,
            reply_drafts.c.case_id == case["id"],
            reply_drafts.c.audience == "guest",
            reply_drafts.c.status == "sent",
        )
    ):
        try:
            earlier = Brief.model_validate(row["brief"])
        except ValueError:
            continue
        if not any(
            p.key == "unknown_finding_out" and p.need_id in answered for p in earlier.points
        ):
            continue
        due |= {pr.due_at for pr in earlier.promises}
        if earlier.next_update_at:
            due.add(earlier.next_update_at)
    if not due:
        return
    for pr in await tx.all(
        tx.select(
            promises,
            promises.c.case_id == case["id"],
            promises.c.status == "open",
            promises.c.made_by == "agent",
        )
    ):
        if pr["due_at"] is not None and pr["due_at"] in due:
            await tx.set(promises, pr["id"], status="kept", kept_at=now)


async def send_brief(
    ctx: ToolCtx, tx: Tx, brief: Brief, *, idem_key: str, yield_to_guest: bool = False
) -> dict[str, Any]:
    from app.operating_lessons.guest_reply import ground_assignment_update
    from app.replies.pipeline import run_pipeline

    case = await _case_for(ctx, tx, brief.reservation_id)
    brief = await ground_assignment_update(tx, case, await _fill(tx, brief, case))
    if brief.audience == "guest":
        brief = await _guard_brief(ctx, tx, brief, case)
        brief = _align_next_update(brief, ctx.now())
    result = await run_pipeline(
        tx,
        ctx.services,
        case=case,
        brief=brief,
        mode=ctx.mode,
        idem_key=idem_key,
        session_id=ctx.session_id,
        event_id=ctx.event["id"] if ctx.event else None,
        yield_to_guest=yield_to_guest,
    )
    if result.get("message_id"):
        ctx.turn_messages.append(result["message_id"])
    if result.get("status") == "sent" and case and brief.audience == "guest":
        await _keep_answered_promises(tx, brief, case, ctx.now())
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


def _text_only(p: Point) -> bool:
    return p.key in ("custom", "tip") and bool(p.text_en) and not p.params.get("text")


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
    brief = args.brief
    # A tip or custom point written only in text_en: the offline writer renders params.text.
    if any(_text_only(p) for p in brief.points):
        points = [
            p.model_copy(update={"params": {**p.params, "text": p.text_en}}) if _text_only(p) else p
            for p in brief.points
        ]
        brief = brief.model_copy(update={"points": points})
    # One need: untagged points answer it.
    if len(brief.need_ids) == 1:
        nid = brief.need_ids[0]
        points = [
            p if p.need_id is not None else p.model_copy(update={"need_id": nid})
            for p in brief.points
        ]
        brief = brief.model_copy(update={"points": points})
    if ctx.staged_reply is not None and brief.audience == "guest":
        ctx.staged_reply.add_brief(brief)
        return {"status": "staged", "points": len(brief.points)}
    return await send_brief(ctx, tx, brief, idem_key=ctx.idem_key("message_guest", args))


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
    from app.timeutil import combine_local

    return combine_local(
        rsv["arrival_date"],
        time.fromisoformat(rsv["check_in_time"] or "15:00"),
    )
