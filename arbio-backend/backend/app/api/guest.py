from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from apps.api.deps import get_calls, get_repo, maybe_await
from backend.app.identity.claims import ActorClaims, extract_actor_claims
from backend.app.identity.scope import scope_cases, scope_conversations
from services.inheritance.resolver import (
    FORBIDDEN_GUEST_KNOWLEDGE_IDS,
    resolve_from_repo,
    scrub_raw_credentials,
)

router = APIRouter(tags=["dashboards-guest"])


def _scrub_conversation_for_guest(conv_dict: dict[str, Any]) -> dict[str, Any]:
    """Ensure guest conversation payload contains zero raw access codes (HR3)."""
    cleaned = dict(conv_dict)
    messages = cleaned.get("messages") or []
    safe_messages = []
    for msg in messages:
        if isinstance(msg, dict):
            m = dict(msg)
            if isinstance(m.get("body"), str):
                m["body"] = scrub_raw_credentials(m["body"])
            safe_messages.append(m)
        else:
            safe_messages.append(msg)
    cleaned["messages"] = safe_messages
    return cleaned


@router.get("/dashboards/guest/{reservation_id}")
async def get_guest_dashboard(
    reservation_id: str,
    claims: ActorClaims = Depends(extract_actor_claims),
) -> dict[str, Any]:
    """Strictly guest-scoped dashboard view (HR3 & HR8 enforced).

    Returns:
      - Guest's own reservation
      - Sanitized 4-layer ``ResolvedUnitContext.to_guest_view()`` (zero raw vault codes,
        zero ``aiEligible=false`` / ``kne-8cce5f74aeba`` entries)
      - Masked access codes (vault handles only)
      - Guest's own conversation
      - Active calls for this reservation only
      - Guest's open/linked cases (guest-facing projection only) and ``guestFacingStatus``
    """
    # HR8: Strict actor isolation
    if claims.role == "guest":
        if claims.reservation_id and claims.reservation_id.strip() != reservation_id:
            raise HTTPException(
                status_code=403,
                detail={
                    "error": "hr8_guest_scope_violation",
                    "hardRule": "HR8",
                    "message": "Guest actors may only access their own reservation dashboard.",
                },
            )
    elif claims.role in ("vendor", "property"):
        raise HTTPException(
            status_code=403,
            detail={
                "error": "hr8_cross_role_violation",
                "hardRule": "HR8",
                "message": f"Role '{claims.role}' is not permitted to access guest reservation dashboards.",
            },
        )

    repo = get_repo()
    calls = get_calls()

    reservation = await maybe_await(repo.get_reservation(reservation_id))
    if reservation is None:
        raise HTTPException(status_code=404, detail=f"Reservation not found: {reservation_id}")

    # 1. Sanitized 4-layer unit context (HR3 + HR8)
    unit_view: dict[str, Any] | None = None
    try:
        resolved = await resolve_from_repo(repo, reservation.unit_resource_id, audience="guest")
        unit_view = resolved.to_guest_view()
        if isinstance(unit_view.get("knowledge"), list):
            unit_view["knowledge"] = [
                k
                for k in unit_view["knowledge"]
                if k.get("resourceId") not in FORBIDDEN_GUEST_KNOWLEDGE_IDS
            ]
    except KeyError:
        unit_view = None

    # 2. Masked access codes (HR3: NEVER raw digits in dashboard JSON)
    masked_codes = await maybe_await(
        repo.get_access_codes_for_reservation(reservation_id, masked=True)
    )

    # 3. Guest's own conversation
    conversation = await maybe_await(repo.get_conversation_by_reservation(reservation_id))
    if conversation is not None and claims.role == "guest" and claims.reservation_id:
        scoped_convs = scope_conversations([conversation], claims)
        conversation = scoped_convs[0] if scoped_convs else None
    conversation_payload = (
        _scrub_conversation_for_guest(conversation.model_dump(by_alias=True))
        if conversation is not None
        else None
    )

    # 4. Active calls for THIS reservation only
    repo_calls = await maybe_await(repo.list_call_sessions(active_only=True))
    live_calls = calls.list_sessions(active_only=True)
    seen_call_ids: set[str] = set()
    active_calls: list[dict[str, Any]] = []
    for session in [*live_calls, *repo_calls]:
        if session.id in seen_call_ids:
            continue
        if session.reservation_resource_id == reservation_id:
            seen_call_ids.add(session.id)
            active_calls.append(session.model_dump(by_alias=True))

    # 5. Guest's linked cases (guest-facing projection ONLY — zero internal notes/drafts/hypotheses)
    all_cases = await maybe_await(repo.list_cases())
    if claims.role == "guest" and claims.reservation_id:
        scoped = scope_cases(all_cases, claims)
        matching_cases = [c for c in scoped if reservation_id in c.reservation_resource_ids]
    else:
        matching_cases = [c for c in all_cases if reservation_id in c.reservation_resource_ids]

    open_cases = [c for c in matching_cases if c.status not in ("resolved", "closed_unresolved")]
    guest_cases = [
        {
            "id": c.id,
            "title": scrub_raw_credentials(c.title),
            "priority": c.priority,
            "status": c.status,
            "slaLabel": c.sla_label,
            "guestFacingStatus": scrub_raw_credentials(
                c.guest_facing_status or "Our team is actively working on your request."
            ),
            "openedAt": c.opened_at,
            "updatedAt": c.updated_at,
        }
        for c in matching_cases
    ]

    primary_status = (
        scrub_raw_credentials(open_cases[0].guest_facing_status)
        if open_cases and open_cases[0].guest_facing_status
        else ("Our team is assisting with your open request." if open_cases else "All set for your stay.")
    )

    return {
        "scope": "guest",
        "reservationId": reservation.resource_id,
        "reservation": reservation.model_dump(by_alias=True),
        "unitContext": unit_view,
        "accessCodes": [ac.model_dump(by_alias=True) for ac in masked_codes],
        "conversation": conversation_payload,
        "activeCalls": active_calls,
        "cases": guest_cases,
        "openCaseCount": len(open_cases),
        "guestFacingStatus": primary_status,
    }
