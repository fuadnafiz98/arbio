"""Metrics summary (plan sections 6 and 24.12). Role ``admin``.

Read from ClickHouse (``llm_calls``, ``reply_log``, ``task_runs_log``) when it answers.
When ClickHouse is off or unreachable, the same numbers are computed from Postgres
(session messages, reply drafts, task runs) and the response says ``"source": "postgres"``.
Minutes to first answer and cases closed without staff come from Postgres either way.
"""

import statistics
from typing import Annotated, Any

import sqlalchemy as sa
from fastapi import APIRouter, Depends, Query

from app.api.deps import get_services, jsonable
from app.cases.service import first_reply_due
from app.db.models import (
    agent_sessions,
    cases,
    conversations,
    decisions,
    findings,
    messages,
    reply_drafts,
    scheduled_tasks,
    session_messages,
    task_runs,
)
from app.db.session import Tx
from app.identity.claims import ADMIN, Claims
from app.services import Services

router = APIRouter(prefix="/metrics", tags=["metrics"])

AdminClaims = Annotated[Claims, Depends(ADMIN)]
Svc = Annotated[Services, Depends(get_services)]

# A blended price per million tokens (input and output) for the cost estimate.
EUR_PER_MILLION_TOKENS = 0.60
REPLY_SENDERS = ("agent", "staff")


def _eur(tokens: float, rate: float) -> float:
    return round(tokens / 1_000_000 * rate, 4)


def _cost(per_case: list[tuple[int, int]], rate: float) -> dict[str, Any]:
    totals = [t for _, t in per_case]
    total = sum(totals)
    n = len(per_case)
    top = sorted(per_case, key=lambda x: -x[1])[:10]
    return {
        "cases": n,
        "tokens_total": total,
        "tokens_per_case": round(total / n, 1) if n else 0,
        "eur_total": _eur(total, rate),
        "eur_per_case": _eur(total / n, rate) if n else 0,
        "eur_per_million_tokens": rate,
        "top_cases": [{"case_id": c, "tokens": t, "eur": _eur(t, rate)} for c, t in top],
    }


def _tiers(rows: list[tuple[int, int, int]]) -> list[dict[str, Any]]:
    calls = sum(c for _, c, _ in rows) or 1
    return [
        {"tier": tier, "calls": c, "tokens": t, "share": round(c / calls, 3)}
        for tier, c, t in sorted(rows)
    ]


# --------------------------------------------------------------------------- ClickHouse


async def _from_clickhouse(services: Any, rate: float) -> dict[str, Any] | None:
    analytics = services.analytics
    per_case = await analytics.query(
        "SELECT case_id, sum(tokens_in + tokens_out) AS tokens FROM llm_calls "
        "WHERE case_id > 0 GROUP BY case_id"
    )
    if per_case is None:
        return None
    tiers = await analytics.query(
        "SELECT tier, count() AS calls, sum(tokens_in + tokens_out) AS tokens FROM llm_calls "
        "GROUP BY tier ORDER BY tier"
    )
    replies = await analytics.query(
        "SELECT count() AS total, sum(staff_edited) AS edited FROM reply_log"
    )
    tasks = await analytics.query(
        "SELECT task_id, any(handler) AS handler, count() AS runs, sum(findings) AS findings "
        "FROM task_runs_log GROUP BY task_id ORDER BY task_id"
    )
    lanes = await analytics.query(
        "SELECT lane, count() AS n FROM decision_log "
        "WHERE lane IN ('rule', 'constrained', 'open') GROUP BY lane"
    )
    if tiers is None or replies is None or tasks is None:
        return None
    total = int((replies[0] if replies else {}).get("total") or 0)
    edited = int((replies[0] if replies else {}).get("edited") or 0)
    lane_counts = {"rule": 0, "constrained": 0, "open": 0}
    if lanes:
        for r in lanes:
            if r.get("lane") in lane_counts:
                lane_counts[r["lane"]] = int(r.get("n") or 0)
    lane_total = sum(lane_counts.values())
    return {
        "cost_per_case": _cost([(int(r["case_id"]), int(r["tokens"])) for r in per_case], rate),
        "tier_mix": _tiers([(int(r["tier"]), int(r["calls"]), int(r["tokens"])) for r in tiers]),
        "replies_edited_by_staff": {
            "sent": total,
            "edited": edited,
            "share": round(edited / total, 3) if total else None,
        },
        "findings_per_task": [
            {
                "task_id": int(r["task_id"]),
                "name": r["handler"],
                "runs": int(r["runs"]),
                "findings": int(r["findings"]),
                "findings_per_run": round(int(r["findings"]) / int(r["runs"]), 3)
                if int(r["runs"])
                else 0,
            }
            for r in tasks
        ],
        "lane_share": {
            "total": lane_total,
            "counts": lane_counts,
            "shares": {
                k: round(v / lane_total, 3) if lane_total else 0.0 for k, v in lane_counts.items()
            },
        }
        if lanes is not None
        else None,
    }


# --------------------------------------------------------------------------- Postgres


async def _pg_cost_and_tiers(tx: Tx, rate: float) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    tokens = sa.func.coalesce(session_messages.c.tokens_in, 0) + sa.func.coalesce(
        session_messages.c.tokens_out, 0
    )
    stmt = (
        sa.select(agent_sessions.c.subject_id, sa.func.sum(tokens))
        .select_from(session_messages)
        .join(agent_sessions, agent_sessions.c.id == session_messages.c.session_id)
        .where(
            session_messages.c.organisation_id == tx.org,
            agent_sessions.c.subject_type == "case",
        )
        .group_by(agent_sessions.c.subject_id)
    )
    per_case = [(int(c), int(t or 0)) for c, t in (await tx.execute(stmt)).all() if t]
    tier_stmt = (
        sa.select(session_messages.c.tier, sa.func.count(), sa.func.sum(tokens))
        .where(session_messages.c.organisation_id == tx.org, session_messages.c.tier.isnot(None))
        .group_by(session_messages.c.tier)
    )
    tiers = [(int(t), int(c), int(s or 0)) for t, c, s in (await tx.execute(tier_stmt)).all()]
    return _cost(per_case, rate), _tiers(tiers)


async def _pg_replies(tx: Tx) -> dict[str, Any]:
    sent = sa.or_(reply_drafts.c.status == "sent", reply_drafts.c.sent_at.isnot(None))
    total = await tx.count(reply_drafts, sent)
    edited = await tx.count(reply_drafts, sent, reply_drafts.c.edited.is_(True))
    return {"sent": total, "edited": edited, "share": round(edited / total, 3) if total else None}


async def _pg_findings(tx: Tx) -> list[dict[str, Any]]:
    tasks = await tx.all(tx.select(scheduled_tasks).order_by(scheduled_tasks.c.id))
    runs = dict(
        (
            await tx.execute(
                sa.select(task_runs.c.task_id, sa.func.count())
                .where(task_runs.c.organisation_id == tx.org)
                .group_by(task_runs.c.task_id)
            )
        ).all()
    )
    found = dict(
        (
            await tx.execute(
                sa.select(findings.c.task_id, sa.func.count())
                .where(findings.c.organisation_id == tx.org, findings.c.task_id.isnot(None))
                .group_by(findings.c.task_id)
            )
        ).all()
    )
    out = []
    for t in tasks:
        n_runs, n_found = int(runs.get(t["id"], 0)), int(found.get(t["id"], 0))
        out.append(
            {
                "task_id": t["id"],
                "name": t["name"],
                "runs": n_runs,
                "findings": n_found,
                "findings_per_run": round(n_found / n_runs, 3) if n_runs else 0,
            }
        )
    return out


async def _first_answers(tx: Tx, services: Any) -> dict[str, Any]:
    """Minutes from the guest's first message in a case to the first reply, against its deadline."""
    rows = await tx.all(tx.select(cases, cases.c.reservation_id.isnot(None)))
    if not rows:
        return {"cases": 0, "answered": 0, "on_time_share": None}
    rsv_ids = [r["reservation_id"] for r in rows]
    msgs = await tx.all(
        sa.select(
            conversations.c.reservation_id,
            messages.c.at,
            messages.c.direction,
            messages.c.sender_type,
            messages.c.category,
            messages.c.held,
        )
        .select_from(messages)
        .join(conversations, conversations.c.id == messages.c.conversation_id)
        .where(
            messages.c.organisation_id == tx.org,
            conversations.c.counterpart_type == "guest",
            conversations.c.reservation_id.in_(rsv_ids),
        )
        .order_by(messages.c.at)
    )
    by_rsv: dict[str, list[Any]] = {}
    for m in msgs:
        by_rsv.setdefault(m["reservation_id"], []).append(m)
    minutes, on_time, unanswered = [], 0, 0
    now = services.now()
    counted = 0
    for c in rows:
        thread = [m for m in by_rsv.get(c["reservation_id"], []) if m["at"] >= c["created_at"]]
        first_in = next((m for m in thread if m["direction"] == "in"), None)
        if first_in is None:
            continue
        counted += 1
        due = first_reply_due(services, c["priority"], first_in["at"])
        reply = next(
            (
                m
                for m in thread
                if m["direction"] == "out"
                and m["at"] >= first_in["at"]
                and m["sender_type"] in REPLY_SENDERS
                and m["category"] != "checkin_guide"
                and not m["held"]
            ),
            None,
        )
        if reply is None:
            unanswered += 1
            continue
        minutes.append((reply["at"] - first_in["at"]).total_seconds() / 60)
        on_time += int(reply["at"] <= due)
    return {
        "cases": counted,
        "answered": len(minutes),
        "unanswered": unanswered,
        "median_minutes": round(statistics.median(minutes), 1) if minutes else None,
        "avg_minutes": round(statistics.fmean(minutes), 1) if minutes else None,
        "on_time_share": round(on_time / len(minutes), 3) if minutes else None,
        "overdue_now": await tx.count(cases, cases.c.overdue.is_(True), cases.c.status == "open"),
        "at": now,
    }


async def _closed_without_staff(tx: Tx) -> dict[str, Any]:
    closed = await tx.count(cases, cases.c.status == "closed")
    alone = await tx.count(
        cases,
        cases.c.status == "closed",
        cases.c.staff_actions == 0,
        cases.c.taken_over_at.is_(None),
    )
    return {
        "closed": closed,
        "no_staff_action": alone,
        "share": round(alone / closed, 3) if closed else None,
    }


async def _lane_share(tx: Tx) -> dict[str, Any]:
    stmt = (
        sa.select(decisions.c.lane, sa.func.count())
        .where(
            decisions.c.organisation_id == tx.org,
            decisions.c.lane.in_(("rule", "constrained", "open")),
        )
        .group_by(decisions.c.lane)
    )
    counts = {"rule": 0, "constrained": 0, "open": 0}
    for lane, n in (await tx.execute(stmt)).all():
        counts[lane] = int(n)
    total = sum(counts.values())
    return {
        "total": total,
        "counts": counts,
        "shares": {k: round(v / total, 3) if total else 0.0 for k, v in counts.items()},
    }


@router.get("/summary")
async def summary(
    claims: AdminClaims,
    services: Svc,
    eur_per_million_tokens: Annotated[float, Query(gt=0, le=1000)] = EUR_PER_MILLION_TOKENS,
) -> dict:
    rate = eur_per_million_tokens
    ch = await _from_clickhouse(services, rate)
    async with services.db.tx() as tx:
        if ch is None:
            cost, tiers = await _pg_cost_and_tiers(tx, rate)
            body = {
                "cost_per_case": cost,
                "tier_mix": tiers,
                "replies_edited_by_staff": await _pg_replies(tx),
                "findings_per_task": await _pg_findings(tx),
            }
            source = "postgres"
        else:
            body, source = ch, "clickhouse"
        body["first_answer"] = await _first_answers(tx, services)
        body["closed_without_staff"] = await _closed_without_staff(tx)
        lane_source = (
            "clickhouse" if ch is not None and body.get("lane_share") is not None else "postgres"
        )
        if body.get("lane_share") is None:
            body["lane_share"] = await _lane_share(tx)
    return jsonable(
        {
            "source": source,
            "sources": {
                "cost_per_case": source,
                "tier_mix": source,
                "replies_edited_by_staff": source,
                "findings_per_task": source,
                "first_answer": "postgres",
                "closed_without_staff": "postgres",
                "lane_share": lane_source,
            },
            **body,
        }
    )
