"""Danger screen: handled before any lane is chosen (plan section 7, hard rule 1).

If routing flags danger (gas, fire, smoke, carbon monoxide, violence, medical emergency),
code acts immediately: sends the templated safety message with 112 in the guest's language
(worded for gas, fire, water near electrics or a person in danger, else generic),
puts the case in band 1 and person mode, opens an urgent handover, and writes a decision
record. The turn then continues as an assist turn.
"""

import re
from typing import Any

from app.agent.handover import hand_over
from app.db.models import cases, decisions
from app.db.session import Row, Tx
from app.events.stream import Audience
from app.messages.store import conversation_for, send_outbound
from app.replies.templates import SAFETY_TEMPLATES, render_safety

# Which safety text to send, chosen by code from the guest's words. First match wins.
_GAS = re.compile(
    r"gas ?smell|smell(s|ing)? (of |like )?gas|gasgeruch|nach gas|carbon monoxide|kohlenmonoxid",
    re.I,
)
_FIRE = re.compile(r"\bfire\b|smoke(?! detector)|rauch(?!melder)|feuer|brennt", re.I)
_SHOCK = re.compile(r"electric shock|stromschlag", re.I)
_WET = re.compile(r"water|wasser|leak|drip|flood|tropf", re.I)
_ELECTRIC = re.compile(r"light|lamp|socket|electric|strom|steckdose|\blicht", re.I)
_PERSON = re.compile(
    r"locked (herself|himself|themselves|myself|inside)|eingeschlossen|eingesperrt"
    r"|unconscious|bewusstlos|injur|verletz|ambulance|not breathing",
    re.I,
)


def danger_kind(text: str) -> str:
    """gas, fire, water_electric, person or generic."""
    if _GAS.search(text):
        return "gas"
    if _FIRE.search(text):
        return "fire"
    sentences = re.split(r"[.!?\n]+", text)
    if _SHOCK.search(text) or any(_WET.search(s) and _ELECTRIC.search(s) for s in sentences):
        return "water_electric"
    if _PERSON.search(text):
        return "person"
    return "generic"


async def screen_danger(
    tx: Tx,
    services: Any,
    case: Row,
    text: str,
    *,
    event_id: int | None = None,
    batch_event_ids: tuple[int, ...] = (),
    session_id: int | None = None,
) -> Row:
    """Apply hard rule 1 immediately before any lane runs."""
    now = services.now()
    lang = case["language"] if case["language"] in SAFETY_TEMPLATES else "en"
    kind = danger_kind(text)
    conv = await conversation_for(
        tx, reservation_id=case["reservation_id"], counterpart_ref=case["sender_ref"]
    )
    msg = await send_outbound(
        tx,
        services,
        conversation=conv,
        text=render_safety(lang, kind=kind),
        sender_type="agent",
        sender_name="Arbio assistant (automated)",
        source="engine",
        at=now,
        language=lang,
        case_id=case["id"],
        category="alert",
        priority="urgent",
        event_id=event_id,
        idem_key=f"emergency:{case['id']}:{event_id or now.isoformat()}",
    )
    row = await hand_over(tx, services, case, "Possible danger: " + text[:150], due_at=now)
    row = await tx.set(
        cases,
        case["id"],
        priority="critical",
        priority_rank=10,
        rank_band=1,
        rank_score=10_000,
        rank_reasons=["danger flagged"],
        ranked_at=now,
        flags=sorted(set(row["flags"] or []) | {"danger"}),
    )
    assert row is not None
    await tx.insert(
        decisions,
        {
            "session_id": session_id,
            "event_id": event_id,
            "case_id": case["id"],
            "actor": "agent",
            "tool": "danger_screen",
            "decided": "danger_screen: safety message recorded, band 1, urgent staff handover opened",
            "lane": "danger",
            "rule_ids": [],
            "verdict": "done",
            "level": "allow",
            "result": {"message_id": msg["id"], "emergency_number": "112", "kind": kind},
            "at": now,
        },
    )
    tx.after_commit(
        lambda: services.bus.publish(
            "case.ranked",
            case["id"],
            "band 1: danger flagged, urgent staff handover opened",
            now,
            Audience(),
            case_id=case["id"],
            rank_band=1,
            rank_score=10_000,
            rank_reasons=["danger flagged"],
        )
    )
    if event_id is not None:
        tx.after_commit(
            lambda: services.bus.publish(
                "case.emergency_alert",
                msg["id"],
                "Emergency message recorded",
                now,
                event_ids=batch_event_ids or (event_id,),
            )
        )
    return row
