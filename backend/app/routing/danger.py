"""Danger screen: handled before any lane is chosen (plan section 7, hard rule 1).

If routing flags danger (gas, fire, smoke, carbon monoxide, violence, medical emergency),
code acts immediately: sends the templated safety message with 112 in the guest's language,
puts the case in band 1 and person mode, pages the on-call person, and writes a decision
record. The turn then continues as an assist turn.
"""

from typing import Any

from app.agent.handover import EMERGENCY, hand_over
from app.db.models import cases, decisions
from app.db.session import Row, Tx
from app.events.stream import Audience
from app.messages.store import conversation_for, send_outbound


async def screen_danger(
    tx: Tx,
    services: Any,
    case: Row,
    text: str,
    *,
    event_id: int | None = None,
    session_id: int | None = None,
) -> Row:
    """Apply hard rule 1 immediately before any lane runs."""
    now = services.now()
    lang = case["language"] if case["language"] in EMERGENCY else "en"
    conv = await conversation_for(
        tx, reservation_id=case["reservation_id"], counterpart_ref=case["sender_ref"]
    )
    msg = await send_outbound(
        tx,
        services,
        conversation=conv,
        text=EMERGENCY[lang],
        sender_type="agent",
        sender_name="Arbio assistant (automated)",
        source="engine",
        at=now,
        language=lang,
        case_id=case["id"],
        category="alert",
        priority="urgent",
        idem_key=f"emergency:{case['id']}:{event_id or now.isoformat()}",
    )
    row = await hand_over(tx, services, case, "Possible danger: " + text[:150])
    row = await tx.set(
        cases,
        case["id"],
        priority="critical",
        priority_rank=10,
        rank_band=1,
        rank_score=10_000,
        rank_reasons=["danger flagged"],
        ranked_at=now,
        flags=sorted(set(row["flags"] or []) | {"danger", "on_call_paged"}),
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
            "decided": "danger_screen: safety template sent, band 1, person mode, on-call paged",
            "lane": "danger",
            "rule_ids": [],
            "verdict": "done",
            "level": "allow",
            "result": {"message_id": msg["id"], "emergency_number": "112"},
            "at": now,
        },
    )
    tx.after_commit(
        lambda: services.bus.publish(
            "case.ranked",
            case["id"],
            "band 1: danger flagged, on-call paged",
            now,
            Audience(),
            case_id=case["id"],
            rank_band=1,
            rank_score=10_000,
            rank_reasons=["danger flagged"],
        )
    )
    return row
