"""``commitments``: a staff message that promises contact ("someone will get in touch")
with nothing after it that keeps it (plan section 21).

Each one becomes a ``promises`` row: ``broken`` once the stay has ended, else ``open``
with a due time. A promise without a time is due one update interval later during the
stay (section 7: every 60 minutes for a problem in the flat), else two days later.
"""

import re
from datetime import timedelta
from typing import Any

from app.cases.service import open_case_for, update_every
from app.db.models import conversations, messages, promises, reservations
from app.scheduler.handlers.base import (
    BERLIN,
    add_finding,
    departure_at,
    emit_finding,
    iso,
    result,
    unit_rows,
)

PROMISE = re.compile(
    r"\b(someone|somebody|colleagues?|we|i|they|team|he|she)\b[^.!?]{0,60}?"
    r"\b(will|'ll|shall|are going to)\s+(contact|get in touch|be in touch|get back|"
    r"come back to you|update you|call you|write to you|reach out|let you know)"
    r"|jemand meldet sich|wir melden uns|melden uns|meldet sich|melden sich bei (ihnen|dir|euch)|"
    r"(will|'ll) be in touch",
    re.IGNORECASE,
)
MONEY = re.compile(
    r"compensat|refund|gesture|goodwill|reimburs|entschädig|erstatt|kulanz|gutschrift|rimbors|"
    r"rembours|reembols",
    re.IGNORECASE,
)
KEEPERS = ("staff", "agent")


def is_promise(text: str) -> bool:
    return bool(PROMISE.search(text or ""))


async def run(services: Any, task: Any) -> dict[str, Any]:
    now = services.now()
    events = found = 0
    async with services.db.tx() as tx:
        units = await unit_rows(tx)
        convs = {
            c["id"]: c
            for c in await tx.all(
                tx.select(conversations, conversations.c.counterpart_type == "guest")
            )
        }
        if not convs:
            return result()
        outgoing = await tx.all(
            tx.select(
                messages,
                messages.c.conversation_id.in_(list(convs)),
                messages.c.direction == "out",
                messages.c.sender_type.in_(KEEPERS),
                messages.c.at <= now,
            ).order_by(messages.c.conversation_id, messages.c.at, messages.c.id)
        )
        by_conv: dict[int, list[Any]] = {}
        for m in outgoing:
            by_conv.setdefault(m["conversation_id"], []).append(m)
        for conv_id, thread in by_conv.items():
            for i, msg in enumerate(thread):
                if msg["sender_type"] != "staff" or not is_promise(msg["text"]):
                    continue
                if thread[i + 1 :]:
                    continue  # a later message by a person or the agent followed it up
                conv = convs[conv_id]
                rsv = (
                    await tx.get(reservations, conv["reservation_id"])
                    if conv["reservation_id"]
                    else None
                )
                ended = rsv is not None and departure_at(rsv) <= now
                case = await open_case_for(tx, rsv["resource_id"]) if rsv else None
                promise = await _ensure_promise(tx, services, msg, rsv, case, ended)
                money = bool(MONEY.search(msg["text"]))
                unit = units.get(rsv["unit_id"]) if rsv else None
                who = (rsv["guest_name"] if rsv else None) or conv["counterpart_ref"]
                made = msg["at"].astimezone(BERLIN)
                state = "broken: the stay ended with nothing sent" if ended else "still open"
                summary = (
                    f"{msg['sender_name'] or 'Staff'} promised {who} on {made:%d %b %H:%M}: "
                    f"“{_clip(msg['text'])}”; {state}"
                )
                finding = await add_finding(
                    tx,
                    services,
                    task,
                    check="commitments",
                    dedupe_key=f"commitments:{msg['id']}",
                    summary=summary,
                    situation_type="compensation_request" if money else None,
                    subject_ref=f"promise:{promise['id']}",
                    proof=[f"msg:{msg['id']}", f"promise:{promise['id']}"],
                    affected_stays=[rsv["resource_id"]] if rsv else [],
                    deadline_at=promise["due_at"],
                    city=unit["city"] if unit else None,
                    property_id=unit["property_id"] if unit else None,
                    severity=80 if ended else 60,
                    case_id=case["id"] if case else None,
                )
                if finding is None:
                    continue
                found += 1
                refs = {
                    "reservation_id": rsv["resource_id"] if rsv else None,
                    "message_id": msg["id"],
                    "promise_id": promise["id"],
                    "promise_text": msg["text"],
                    "made_at": iso(msg["at"]),
                    "situation_type": "compensation_request" if money else None,
                }
                events += await emit_finding(tx, services, finding, refs)
    return result(events, found)


async def _ensure_promise(
    tx: Any, services: Any, msg: Any, rsv: Any, case: Any, ended: bool
) -> Any:
    source_ref = f"msg:{msg['id']}"
    existing = await tx.first(tx.select(promises, promises.c.source_ref == source_ref))
    if existing is not None:
        return existing
    made_on = msg["at"].astimezone(BERLIN).date()
    during = rsv is not None and not ended and rsv["arrival_date"] <= made_on
    minutes = update_every(services, "during_stay") if during else None
    due = msg["at"] + (timedelta(minutes=minutes) if minutes else timedelta(days=2))
    return await tx.insert(
        promises,
        {
            "case_id": case["id"] if case else None,
            "reservation_id": rsv["resource_id"] if rsv else None,
            "to_whom": "guest",
            "text": msg["text"],
            "due_at": due,
            "made_by": msg["sender_name"] or "staff",
            "source_ref": source_ref,
            "status": "broken" if ended else "open",
            "created_at": msg["at"],  # when it was made, not when it was found
        },
    )


def _clip(text: str, n: int = 160) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= n else text[: n - 1] + "…"
