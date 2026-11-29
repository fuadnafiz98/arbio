"""``unanswered``: the guest wrote last, or only an automatic reply followed, and the
first-reply deadline has passed (plan sections 7 and 21).

A stay that ended more than 48 hours ago is skipped unless a message asks for
something that still matters after the stay (money, an invoice, a lost item, a promise
not kept); questions about arriving are moot by then. A thank-you that closes a thread
needs no reply. With a model configured, the small model makes the "still a request"
call for ended stays; the offline rule below answers otherwise.

The deadline runs from the first guest message nobody answered. A second miss on the
same message puts the case on the admin board as overdue.
"""

import re
from datetime import datetime, timedelta
from typing import Any

from pydantic import BaseModel

from app.cases.service import first_reply_due, open_case_for, stay_phase
from app.db.models import cases, conversations, findings, messages, reservations
from app.events.queue import guest_event_pending
from app.events.stream import Audience
from app.messages.acknowledgment import counts_as_guest_reply
from app.scheduler.handlers.base import (
    BERLIN,
    add_finding,
    departure_at,
    emit_finding,
    iso,
    result,
    unit_rows,
)

ENDED_GRACE = timedelta(hours=48)

REQUEST = re.compile(
    r"\?|\b(can|could|would|will you|please|pls|need|want|refund|money|compensat\w*|"
    r"bitte|können|könnten|kann|darf|möchte|brauchen|gibt es|"
    r"pouvez|pourriez|possible|potete|potrei|avete|puede|podemos)\b",
    re.IGNORECASE,
)
# A request that still needs an answer once the stay is over.
AFTER_STAY = re.compile(
    r"refund|money|compensat|reimburs|gesture|invoice|receipt|charged?\b|deposit|"
    r"\blost\b|forgot|left (?:my|our|a|the)\b|review|promis|nobody|no one|contact me|"
    r"erstatt|geld|entschädig|rechnung|quittung|kaution|vergessen|liegen gelassen|"
    r"rimbors|fattura|rembours|facture|reembolso|factura",
    re.IGNORECASE,
)
THANKS = re.compile(
    r"\b(thanks?|thank you|danke|vielen dank|merci|grazie|gracias|obrigad[oa]|cheers|bye|"
    r"tschüss|ciao|all good|ok now|war super|perfect)\b",
    re.IGNORECASE,
)


class _StillRequest(BaseModel):
    still_needs_answer: bool
    reason: str = ""


def is_request(text: str) -> bool:
    return bool(REQUEST.search(text or ""))


def is_closing(text: str) -> bool:
    """A short thank-you or goodbye with nothing asked."""
    text = text or ""
    return bool(THANKS.search(text)) and not is_request(text) and len(text.split()) <= 15


def offline_after_stay_request(texts: list[str]) -> bool:
    return any(AFTER_STAY.search(t or "") for t in texts)


async def _after_stay_request(services: Any, texts: list[str]) -> bool:
    offline = offline_after_stay_request(texts)
    llm = getattr(services, "llm", None)
    if llm is None or not llm.available(1):
        return offline
    from app.llm.types import ModelOutput, Prompt, Turn

    async def fallback() -> ModelOutput:
        return ModelOutput(
            text=None,
            tool_calls=[],
            model="offline-policy",
            tier=0,
            data=_StillRequest(still_needs_answer=offline),
        )

    prompt = Prompt(
        system=(
            "A guest's stay ended days ago. Decide whether these unanswered messages still "
            "ask for something that needs an answer after the stay (money, compensation, "
            "an invoice, a lost item, a promise that was not kept). Questions about "
            "arriving or checking in are moot. Thank-yous need no answer."
        ),
        turns=[Turn(role="user", text="\n---\n".join(texts))],
    )
    try:
        out = await llm.ask(1, prompt, schema=_StillRequest, offline=fallback, purpose="unanswered")
    except Exception:  # a failed model call falls back to the rule, never fails the check
        return offline
    return bool(out.data.still_needs_answer) if out.data is not None else offline


async def run(services: Any, task: Any) -> dict[str, Any]:
    now = services.now()
    events = found = 0
    overdue_cases: list[int] = []
    candidates: list[tuple[Any, Any, Any, list[Any], datetime, str]] = []
    deferred = 0
    async with services.db.tx() as tx:
        units = await unit_rows(tx)
        convs = await tx.all(
            tx.select(conversations, conversations.c.counterpart_type == "guest").order_by(
                conversations.c.id
            )
        )
        if not convs:
            return result()
        rows = await tx.all(
            tx.select(
                messages,
                messages.c.conversation_id.in_([c["id"] for c in convs]),
                messages.c.at <= now,
                messages.c.delivery_status.is_distinct_from("scheduled"),
            ).order_by(messages.c.conversation_id, messages.c.at, messages.c.id)
        )
        by_conv: dict[int, list[Any]] = {}
        for m in rows:
            by_conv.setdefault(m["conversation_id"], []).append(m)
        for conv in convs:
            pending = _pending(by_conv.get(conv["id"], []))
            if not pending:
                continue
            rsv = (
                await tx.get(reservations, conv["reservation_id"])
                if conv["reservation_id"]
                else None
            )
            texts = [m["text"] for m in pending]
            if rsv is not None and now - departure_at(rsv) > ENDED_GRACE:
                if not await _after_stay_request(services, texts):
                    continue
            elif is_closing(texts[-1]):
                continue
            case = await open_case_for(tx, rsv["resource_id"]) if rsv else None
            if case is not None and case["mode"] == "person":
                continue
            first, last = pending[0], pending[-1]
            deadline = _deadline(services, case, rsv, first["at"])
            if deadline > now:
                continue
            # The live turn for this message is still queued or running: not missed yet.
            if rsv and await guest_event_pending(tx, rsv["resource_id"], now=now):
                continue
            dedupe = f"unanswered:{conv['id']}:{last['id']}"
            seen = await tx.first(tx.select(findings, findings.c.dedupe_key == dedupe))
            if seen is not None:
                # The finding woke the session. A whole reply window later with still no
                # reply is the second miss: the case goes on the admin board as overdue.
                if case is not None and not case["overdue"]:
                    again = first_reply_due(services, _priority(case, rsv, now), seen["at"])
                    if again <= now:
                        await _miss(tx, services, case, overdue=True, at_least=2)
                        overdue_cases.append(case["id"])
                continue
            candidates.append((conv, rsv, case, pending, deadline, dedupe))
        # Each finding wakes an agent turn. After a seed or an outage the backlog can be
        # dozens of threads at once, which swamps the workers and delays live guests. Wake
        # the most urgent few per sweep; the rest are found by the next sweep (5 min).
        candidates.sort(key=lambda c: _urgency(c[2], c[1], c[3][-1], now))
        limit = int(getattr(services.settings, "unanswered_wake_limit", 0) or 0)
        deferred = max(0, len(candidates) - limit) if limit else 0
        for conv, rsv, case, pending, deadline, dedupe in (
            candidates[:limit] if limit else candidates
        ):
            first, last = pending[0], pending[-1]
            unit = units.get(rsv["unit_id"]) if rsv else None
            who = (rsv["guest_name"] if rsv else None) or conv["counterpart_ref"]
            summary = (
                f"{who} wrote {len(pending)} message{'s' if len(pending) > 1 else ''} "
                f"with no reply since {first['at'].astimezone(BERLIN):%a %d %b %H:%M}; "
                f"first reply was due {deadline.astimezone(BERLIN):%a %d %b %H:%M}: "
                f"“{_clip(last['text'])}”"
            )
            finding = await add_finding(
                tx,
                services,
                task,
                check="unanswered",
                dedupe_key=dedupe,
                summary=summary,
                subject_ref=rsv["resource_id"] if rsv else conv["counterpart_ref"],
                proof=[f"msg:{m['id']}" for m in pending],
                affected_stays=[rsv["resource_id"]] if rsv else [],
                deadline_at=deadline,
                city=unit["city"] if unit else None,
                property_id=unit["property_id"] if unit else None,
                severity=80 if now - deadline > timedelta(hours=1) else 65,
                case_id=case["id"] if case else None,
            )
            if finding is None:
                continue
            found += 1
            if case is not None:
                missed = case["missed_deadlines"] + 1
                await _miss(tx, services, case, overdue=missed >= 2)
                if missed >= 2:
                    overdue_cases.append(case["id"])
            refs = {
                "reservation_id": rsv["resource_id"] if rsv else None,
                "last_message_id": last["id"],
                "deadline_at": iso(deadline),
                "situation_type": None,
            }
            events += await emit_finding(tx, services, finding, refs)
    for case_id in overdue_cases:
        services.bus.publish("case.updated", case_id, "case overdue", now, Audience())
    return result(events, found, overdue=len(overdue_cases), deferred=deferred)


def _urgency(case: Any, rsv: Any, last: Any, now: datetime) -> tuple[int, int, float]:
    """Sort key: critical cases, then stays not yet ended, then the newest message first."""
    critical = 0 if case is not None and case["priority"] == "critical" else 1
    ended = 1 if rsv is not None and departure_at(rsv) < now else 0
    return (critical, ended, -last["at"].timestamp())


def _pending(thread: list[Any]) -> list[Any]:
    """Guest messages after the last reply by a person or the agent."""
    last_reply = -1
    for i, m in enumerate(thread):
        if counts_as_guest_reply(m):
            last_reply = i
    return [
        m
        for m in thread[last_reply + 1 :]
        if m["direction"] == "in" and m["sender_type"] == "guest"
    ]


def _priority(case: Any, rsv: Any, at: datetime) -> str:
    if case is not None and case["priority"] == "critical":
        return "critical"
    return stay_phase(rsv, at)


def _deadline(services: Any, case: Any, rsv: Any, received: datetime) -> datetime:
    """Due time of the first unanswered message; the case's own deadline if earlier."""
    due = first_reply_due(services, _priority(case, rsv, received), received)
    if case is not None and case["first_reply_due_at"] is not None:
        return min(due, case["first_reply_due_at"])
    return due


async def _miss(tx: Any, services: Any, case: Any, *, overdue: bool, at_least: int = 1) -> None:
    values: dict[str, Any] = {
        "missed_deadlines": max(case["missed_deadlines"] + 1, at_least),
        "updated_at": services.now(),
    }
    if overdue:
        values["overdue"] = True
    await tx.set(cases, case["id"], **values)


def _clip(text: str, n: int = 140) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= n else text[: n - 1] + "…"
