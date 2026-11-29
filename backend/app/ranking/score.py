"""Rank scoring for cases, tickets, and faults.

Rank decides what a person sees first. It never reorders either event queue.

Design note: rank only orders what people see, and both queues stay first in first out,
so an urgent case reaches the top of the screen without older events being skipped. It
also means an urgent event is not processed ahead of events already waiting in its queue.
"""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from app.db.models import (
    OPEN_TICKET_STATUSES,
    cases,
    faults,
    impacts,
    needs,
    ticket_links,
    tickets,
)
from app.db.session import Tx
from app.events.stream import Audience
from app.ranking.bands import case_band, ticket_own_band
from app.rules.evaluator import matches
from app.rules.snapshot import FactSnapshot, build_snapshot
from app.rules.store import active_rank_rules

BAND_TO_PRIORITY = {
    1: ("critical", 10),
    2: ("urgent", 20),
    3: ("during_stay", 30),
    4: ("before_arrival", 40),
    5: ("after_stay", 60),
}


@dataclass
class RankResult:
    band: int
    score: int
    reasons: list[str] = field(default_factory=list)


def score_case_snapshot(snap: FactSnapshot, rank_rules: list[dict[str, Any]]) -> RankResult:
    """Pure computation of ``(band, score, reasons)`` from snapshot and active ``rank`` rules."""
    band, reasons = case_band(snap)
    score = 0

    # Inside band 1, danger comes first, then the longest wait.
    if band == 1:
        if snap.get("case.danger") is True:
            score += 10_000
        wait = snap.get("case.guest_waiting_minutes")
        if isinstance(wait, int | float) and wait > 0:
            score += int(wait) * 10
            reasons.append(f"waiting {int(wait)} minutes")

    for rule in rank_rules:
        if rule.get("kind") != "rank" or rule.get("status", "active") != "active":
            continue
        if matches(rule.get("when"), snap):
            then = rule.get("then") or {}
            weight = int(then.get("weight", 0))
            if weight:
                score += weight
                reason = then.get("reason") or rule.get("why") or f"rank rule {rule.get('id')}"
                if reason not in reasons:
                    reasons.append(str(reason))

    return RankResult(band=band, score=score, reasons=reasons)


async def rank_case(
    tx: Tx,
    services: Any,
    case_id: int,
    *,
    snap: FactSnapshot | None = None,
    observations: dict[str, Any] | None = None,
) -> RankResult | None:
    case = await tx.get(cases, case_id)
    if case is None:
        return None
    if snap is None:
        need = await tx.first(
            tx.select(needs, needs.c.case_id == case_id, needs.c.status == "open").order_by(
                needs.c.id
            )
        )
        snap = await build_snapshot(tx, services, case=case, need=need, observations=observations)
    rules = await active_rank_rules(tx)
    res = score_case_snapshot(snap, rules)
    now = services.now()
    prio, prio_rank = BAND_TO_PRIORITY.get(res.band, ("during_stay", 30))
    await tx.set(
        cases,
        case_id,
        rank_band=res.band,
        rank_score=res.score,
        rank_reasons=res.reasons,
        ranked_at=now,
        priority=prio if res.band <= 2 else case["priority"],
        priority_rank=min(case["priority_rank"], prio_rank) if res.band <= 2 else prio_rank,
    )
    tx.after_commit(
        lambda: services.bus.publish(
            "case.ranked",
            case_id,
            f"band {res.band} (score {res.score})",
            now,
            Audience(),
            case_id=case_id,
            rank_band=res.band,
            rank_score=res.score,
            rank_reasons=res.reasons,
        )
    )
    return res


def _ticket_deadline_score(ticket: dict[str, Any], now: datetime) -> tuple[int, list[str]]:
    score = 0
    reasons: list[str] = []
    for col, label in (
        ("answer_by", "answer deadline"),
        ("decide_by", "decision deadline"),
        ("due_at", "due time"),
    ):
        dt = ticket.get(col)
        if dt is None:
            continue
        mins = (dt - now).total_seconds() / 60.0
        if mins <= 0:
            score += 50 + min(200, int(-mins))
            reasons.append(f"{label} overdue")
        elif mins <= 60:
            score += 30
            reasons.append(f"{label} within 60 min")
        elif mins <= 24 * 60:
            score += 10
    return score, reasons


async def rank_ticket(tx: Tx, services: Any, ticket_id: int) -> RankResult | None:
    ticket = await tx.get(tickets, ticket_id)
    if ticket is None:
        return None
    now = services.now()
    # Collect linked case ids from ticket fields, ticket_links, needs, and faults/impacts.
    case_ids: set[int] = set(ticket["case_ids"] or [])
    if ticket["case_id"]:
        case_ids.add(int(ticket["case_id"]))
    link_rows = await tx.all(tx.select(ticket_links, ticket_links.c.ticket_id == ticket_id))
    need_ids: set[int] = set()
    fault_ids: set[int] = set()
    if ticket["need_id"]:
        need_ids.add(int(ticket["need_id"]))
    if ticket["fault_id"]:
        fault_ids.add(int(ticket["fault_id"]))
    for lr in link_rows:
        if lr["subject_type"] == "case":
            case_ids.add(int(lr["subject_id"]))
        elif lr["subject_type"] == "need":
            need_ids.add(int(lr["subject_id"]))
        elif lr["subject_type"] == "fault":
            fault_ids.add(int(lr["subject_id"]))
    if need_ids:
        for n in await tx.all(tx.select(needs, needs.c.id.in_(list(need_ids)))):
            case_ids.add(int(n["case_id"]))
    if fault_ids:
        for imp in await tx.all(
            tx.select(
                impacts, impacts.c.fault_id.in_(list(fault_ids)), impacts.c.case_id.isnot(None)
            )
        ):
            case_ids.add(int(imp["case_id"]))

    reasons: list[str] = []
    if case_ids:
        linked_cases = await tx.all(tx.select(cases, cases.c.id.in_(list(case_ids))))
        open_cases = [c for c in linked_cases if c["status"] == "open"] or linked_cases
        band = min(int(c["rank_band"] or 3) for c in open_cases)
        best_case_score = max(
            int(c["rank_score"] or 0) for c in open_cases if int(c["rank_band"] or 3) == band
        )
        score = best_case_score
        reasons.append(f"linked to band {band} case(s)")
    else:
        band, own_reasons = ticket_own_band(dict(ticket), now)
        score = 0
        reasons.extend(own_reasons)

    dl_score, dl_reasons = _ticket_deadline_score(dict(ticket), now)
    score += dl_score
    reasons.extend(dl_reasons)

    # Count how many open tickets depend on this one.
    dependents = await tx.count(
        tickets,
        tickets.c.status.in_(OPEN_TICKET_STATUSES),
        tickets.c.depends_on.any(ticket_id),
    )
    if dependents > 0:
        score += dependents * 15
        reasons.append(f"{dependents} ticket(s) waiting on this")

    reasons = list(dict.fromkeys(reasons))
    await tx.set(
        tickets,
        ticket_id,
        rank_band=band,
        rank_score=score,
        rank_reasons=reasons,
    )
    from app.tickets.service import audience_for

    row_after = await tx.get(tickets, ticket_id)
    if row_after is not None:
        aud = audience_for(row_after)
        tx.after_commit(
            lambda: services.bus.publish(
                "ticket.ranked",
                ticket_id,
                f"band {band} (score {score})",
                now,
                aud,
                rank_band=band,
                rank_score=score,
                rank_reasons=reasons,
            )
        )
    return RankResult(band=band, score=score, reasons=reasons)


async def rank_fault(tx: Tx, services: Any, fault_id: int) -> RankResult | None:
    f = await tx.get(faults, fault_id)
    if f is None:
        return None
    imps = await tx.all(
        tx.select(impacts, impacts.c.fault_id == fault_id, impacts.c.state != "ruled_out")
    )
    case_ids = [int(i["case_id"]) for i in imps if i["case_id"]]
    reasons: list[str] = []
    if case_ids:
        linked = await tx.all(tx.select(cases, cases.c.id.in_(case_ids)))
        open_cases = [c for c in linked if c["status"] == "open"] or linked
        band = min(int(c["rank_band"] or 3) for c in open_cases)
        score = max(
            int(c["rank_score"] or 0) for c in open_cases if int(c["rank_band"] or 3) == band
        )
        reasons.append(f"affects {len(imps)} stay(s)")
    else:
        band = 2 if f["family"] in ("lock_battery", "double_booking") else 3
        score = len(imps) * 20
        reasons.append(f"fault ({f['kind']})")
    if len(imps) > 1:
        score += len(imps) * 15
    await tx.set(
        faults,
        fault_id,
        rank_band=band,
        rank_score=score,
        rank_reasons=reasons,
    )
    return RankResult(band=band, score=score, reasons=reasons)


async def rank_linked(
    tx: Tx,
    services: Any,
    *,
    case_id: int | None = None,
    fault_id: int | None = None,
    snap: FactSnapshot | None = None,
    observations: dict[str, Any] | None = None,
) -> None:
    """Re-rank the case (or fault) and every ticket and fault linked to it."""
    ticket_ids: set[int] = set()
    fault_ids: set[int] = set()

    if case_id is not None:
        await rank_case(tx, services, case_id, snap=snap, observations=observations)
        for t in await tx.all(
            tx.select(
                tickets,
                (tickets.c.case_id == case_id) | tickets.c.case_ids.any(case_id),
            )
        ):
            ticket_ids.add(int(t["id"]))
        need_ids: list[int] = []
        for n in await tx.all(tx.select(needs, needs.c.case_id == case_id)):
            need_ids.append(int(n["id"]))
            if n["fault_id"]:
                fault_ids.add(int(n["fault_id"]))
        for lnk in await tx.all(
            tx.select(
                ticket_links,
                ((ticket_links.c.subject_type == "case") & (ticket_links.c.subject_id == case_id))
                | (
                    (ticket_links.c.subject_type == "need")
                    & ticket_links.c.subject_id.in_(need_ids or [0])
                ),
            )
        ):
            ticket_ids.add(int(lnk["ticket_id"]))
        for imp in await tx.all(tx.select(impacts, impacts.c.case_id == case_id)):
            fault_ids.add(int(imp["fault_id"]))

    if fault_id is not None:
        fault_ids.add(fault_id)

    for fid in fault_ids:
        await rank_fault(tx, services, fid)
        for t in await tx.all(tx.select(tickets, tickets.c.fault_id == fid)):
            ticket_ids.add(int(t["id"]))
        for lnk in await tx.all(
            tx.select(
                ticket_links,
                ticket_links.c.subject_type == "fault",
                ticket_links.c.subject_id == fid,
            )
        ):
            ticket_ids.add(int(lnk["ticket_id"]))

    for tid in ticket_ids:
        await rank_ticket(tx, services, tid)
