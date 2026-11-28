from __future__ import annotations

from collections import defaultdict
from typing import Any

from fastapi import APIRouter

from apps.api.deps import get_app_settings, get_calls, get_repo, maybe_await
from backend.app.clock import clock as sim_clock
from services.sweep import run_quick_sweep
from services.voice.provider import get_voice_provider

router = APIRouter(tags=["metrics"])


@router.get("/metrics")
async def get_metrics() -> dict[str, Any]:
    """Combined operational metrics, ClickHouse trace rollups, sweep counts,
    active call counts, and Aikido runtime firewall status.
    """
    settings = get_app_settings()
    repo = get_repo()
    calls = get_calls()

    cases = await maybe_await(repo.list_cases())
    owed_items = await maybe_await(repo.list_owed_items())
    reservations = await maybe_await(repo.list_reservations())
    units = await maybe_await(repo.list_units())
    jobs = await maybe_await(repo.list_jobs())
    conversations = await maybe_await(repo.list_conversations())
    emails = await maybe_await(repo.list_emails())
    owner_approvals = await maybe_await(repo.list_owner_approvals())

    # Active & historical calls
    repo_calls = await maybe_await(repo.list_call_sessions(active_only=False))
    live_calls = calls.list_sessions(active_only=False)
    merged_calls: dict[str, Any] = {c.id: c for c in repo_calls}
    for lc in live_calls:
        merged_calls[lc.id] = lc

    active_statuses = {"ringing", "connecting", "active_ai", "handoff_ringing", "active_human"}
    calls_by_kind: dict[str, int] = defaultdict(int)
    calls_by_status: dict[str, int] = defaultdict(int)
    active_calls_count = 0
    for session in merged_calls.values():
        calls_by_kind[session.call_kind] += 1
        calls_by_status[session.status] += 1
        if session.status in active_statuses:
            active_calls_count += 1

    # Case & job distributions
    cases_by_priority: dict[str, int] = defaultdict(int)
    cases_by_status: dict[str, int] = defaultdict(int)
    for case in cases:
        cases_by_priority[case.priority] += 1
        cases_by_status[case.status] += 1

    jobs_by_status: dict[str, int] = defaultdict(int)
    for job in jobs:
        jobs_by_status[job.status] += 1

    open_owed_count = sum(1 for i in owed_items if i.status in ("open", "at_risk"))
    unread_convs_count = sum(1 for c in conversations if c.has_unread_messages)
    unread_emails_count = sum(1 for e in emails if not e.read)
    pending_approvals_count = sum(1 for a in owner_approvals if a.status == "pending")

    # ClickHouse / memory trace rollups + blocked firewall probe telemetry
    trace_data = await maybe_await(repo.query_traces(limit=200))
    traces_list = trace_data.get("traces", []) if isinstance(trace_data, dict) else []
    rollups = trace_data.get("rollups", []) if isinstance(trace_data, dict) else []
    trace_source = trace_data.get("source", "memory") if isinstance(trace_data, dict) else "memory"

    blocked_probes = sum(
        int(r.get("calls", 0))
        for r in rollups
        if r.get("frameOutcome") == "aikido_blocked"
    )
    if blocked_probes == 0 and traces_list:
        blocked_probes = sum(
            1 for t in traces_list if t.get("frameOutcome") == "aikido_blocked"
        )

    # OCEL count & storage health
    health = await maybe_await(repo.health())
    counts = health.get("counts", {}) if isinstance(health, dict) else {}

    # Deterministic quick sweep counts
    sweep_report = run_quick_sweep(repo)

    return {
        "timestamp": sim_clock.now_iso(),
        "clock": sim_clock.status(),
        "operational": {
            "units": len(units),
            "reservations": len(reservations),
            "cases": {
                "total": len(cases),
                "open": sum(
                    cnt for st, cnt in cases_by_status.items() if st not in ("resolved", "closed_unresolved")
                ),
                "byPriority": dict(cases_by_priority),
                "byStatus": dict(cases_by_status),
            },
            "owedItems": {
                "total": len(owed_items),
                "open": open_owed_count,
            },
            "jobs": {
                "total": len(jobs),
                "byStatus": dict(jobs_by_status),
            },
            "conversations": {
                "total": len(conversations),
                "unread": unread_convs_count,
            },
            "opsEmails": {
                "total": len(emails),
                "unread": unread_emails_count,
            },
            "ownerApprovalsPending": pending_approvals_count,
            "ocelEvents": counts.get("ocelEvents", 0),
            "facts": counts.get("facts", 0),
        },
        "traces": {
            "source": trace_source,
            "recentCount": len(traces_list),
            "rollups": rollups,
        },
        "sweep": {
            "ranAt": sweep_report.ran_at,
            "totalFindings": len(sweep_report.findings),
            "countsByKind": dict(sweep_report.counts_by_kind),
        },
        "calls": {
            "activeCount": active_calls_count,
            "totalCount": len(merged_calls),
            "byKind": dict(calls_by_kind),
            "byStatus": dict(calls_by_status),
            "provider": get_voice_provider().get_capabilities(),
        },
        "firewall": {
            "enabled": True,
            "blocking": settings.aikido_block,
            "engine": "aikido-zen-python",
            "blockedProbes": blocked_probes,
        },
        "storage": {
            "postgres": health.get("postgres", {}) if isinstance(health, dict) else {},
            "clickhouse": health.get("clickhouse", {}) if isinstance(health, dict) else {},
        },
    }
