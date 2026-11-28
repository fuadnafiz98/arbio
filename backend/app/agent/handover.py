"""Handing a case to a person (plan sections 8, 11 and 20).

Rule 1: any sign of danger goes to a person at once, with the local emergency number.
A case also goes to a person when the agent is stuck, over budget, or the guest asks.
"""

from typing import Any

from app.db.models import cases
from app.db.session import Row, Tx
from app.events.stream import Audience
from app.messages.store import conversation_for, send_outbound

EMERGENCY = {
    "en": "If anyone is in danger, call the emergency number 112 now. A colleague is taking over your message right away.",
    "de": "Wenn jemand in Gefahr ist, rufen Sie bitte sofort den Notruf 112. Eine Kollegin oder ein Kollege übernimmt Ihre Nachricht sofort.",
}


async def hand_over(
    tx: Tx, services: Any, case: Row, reason: str, *, team: str = "guest_comm_de_at"
) -> Row:
    if case["mode"] == "person":
        return case
    from app.tickets.service import create

    await create(
        tx,
        services,
        type="handover",
        title=f"Take over: {reason}"[:200],
        owner_type="team",
        owner_ref=team,
        case_id=case["id"],
        brief={"body": reason},
        goal_key=f"handover:case:{case['id']}",
    )
    row = await tx.set(
        cases,
        case["id"],
        flags=sorted(set(case["flags"] or []) | {"needs_person"}),
        behind_team=team,
        mode="person",
        taken_over_at=services.now(),
        updated_at=services.now(),
    )
    assert row is not None
    services.bus.publish(
        "case.updated", case["id"], f"handed to a person: {reason}", services.now(), Audience()
    )
    return row


async def emergency(tx: Tx, services: Any, case: Row, text: str) -> Row:
    """The emergency number goes out at once, by code, and a person leads."""
    lang = case["language"] if case["language"] in EMERGENCY else "en"
    conv = await conversation_for(
        tx, reservation_id=case["reservation_id"], counterpart_ref=case["sender_ref"]
    )
    await send_outbound(
        tx,
        services,
        conversation=conv,
        text=EMERGENCY[lang],
        sender_type="agent",
        sender_name="Arbio assistant (automated)",
        source="engine",
        at=services.now(),
        language=lang,
        case_id=case["id"],
        category="alert",
        priority="urgent",
        idem_key=f"emergency:{case['id']}:{services.now().isoformat()}",
    )
    row = await hand_over(tx, services, case, "Possible danger: " + text[:150])
    row = await tx.set(
        cases,
        case["id"],
        priority="critical",
        priority_rank=10,
        flags=sorted(set(row["flags"] or []) | {"danger"}),
    )
    assert row is not None
    return row
