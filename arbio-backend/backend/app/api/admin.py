from __future__ import annotations

from collections import defaultdict
from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from apps.api.deps import get_calls, get_repo, maybe_await
from backend.app.clock import clock as sim_clock
from backend.app.identity.claims import ActorClaims, extract_actor_claims
from services.sweep import run_quick_sweep

router = APIRouter(tags=["dashboards-admin"])

_BLOCKED_ADMIN_ROLES = frozenset({"guest", "vendor", "property"})


@router.get("/dashboards/admin")
async def get_admin_dashboard(
    claims: ActorClaims = Depends(extract_actor_claims),
) -> dict[str, Any]:
    """Full Arbio Ops overview dashboard.

    Includes:
      - Cases grouped by priority (``urgent``, ``high``, ``medium``, ``low``)
      - Open / at-risk owed items (commitments ledger)
      - Active voice/video calls
      - Deterministic sweep findings via ``run_quick_sweep(repo)``
      - Unread guest conversations
      - Unread ops emails
      - Simulated / wall clock status
    """
    if claims.role in _BLOCKED_ADMIN_ROLES:
        raise HTTPException(
            status_code=403,
            detail={
                "error": "hr8_admin_scope_violation",
                "hardRule": "HR8",
                "message": f"Role '{claims.role}' is not authorized to access the Ops Admin dashboard.",
            },
        )

    repo = get_repo()
    calls = get_calls()

    cases = await maybe_await(repo.list_cases())
    owed_items = await maybe_await(repo.list_owed_items())
    conversations = await maybe_await(repo.list_conversations())
    emails = await maybe_await(repo.list_emails())
    repo_calls = await maybe_await(repo.list_call_sessions(active_only=True))
    live_calls = calls.list_sessions(active_only=True)

    seen_calls: set[str] = set()
    active_calls: list[dict[str, Any]] = []
    for session in [*live_calls, *repo_calls]:
        if session.id not in seen_calls:
            seen_calls.add(session.id)
            active_calls.append(session.model_dump(by_alias=True))

    by_priority: dict[str, list[dict[str, Any]]] = {
        "urgent": [],
        "high": [],
        "medium": [],
        "low": [],
    }
    status_counts: dict[str, int] = defaultdict(int)
    for case in cases:
        dumped = case.model_dump(by_alias=True)
        prio = case.priority if case.priority in by_priority else "medium"
        by_priority[prio].append(dumped)
        status_counts[case.status] += 1

    open_owed = [
        item.model_dump(by_alias=True)
        for item in owed_items
        if item.status in ("open", "at_risk")
    ]

    unread_conversations = [
        {
            "id": conv.id,
            "reservationResourceId": conv.reservation_resource_id,
            "channel": conv.channel,
            "recipientName": conv.recipient_name,
            "speaker": conv.speaker,
            "latestActivityAt": conv.latest_activity_at,
            "messageCount": len(conv.messages),
            "lastMessagePreview": (conv.messages[-1].body[:140] if conv.messages else ""),
        }
        for conv in conversations
        if conv.has_unread_messages
    ]

    unread_emails = [
        email.model_dump(by_alias=True)
        for email in emails
        if not email.read
    ]

    sweep_report = run_quick_sweep(repo).to_dict()
    clock_status = sim_clock.status()

    return {
        "scope": "admin",
        "clock": clock_status,
        "summary": {
            "totalCases": len(cases),
            "openCases": sum(
                count
                for st, count in status_counts.items()
                if st not in ("resolved", "closed_unresolved")
            ),
            "urgentCases": len(by_priority["urgent"]),
            "highCases": len(by_priority["high"]),
            "openOwedItems": len(open_owed),
            "activeCalls": len(active_calls),
            "sweepFindings": sweep_report["totalFindings"],
            "unreadConversations": len(unread_conversations),
            "unreadOpsEmails": len(unread_emails),
        },
        "casesByPriority": {
            "counts": {k: len(v) for k, v in by_priority.items()},
            "items": by_priority,
        },
        "casesByStatus": dict(status_counts),
        "openOwedItems": open_owed,
        "activeCalls": active_calls,
        "sweep": sweep_report,
        "unreadConversations": unread_conversations,
        "unreadOpsEmails": unread_emails,
    }
