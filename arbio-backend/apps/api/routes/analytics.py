from __future__ import annotations

from collections import defaultdict
from typing import Any

from fastapi import APIRouter, Query

from apps.api.deps import get_repo, maybe_await
from packages.domain.models import utc_now_iso

router = APIRouter(tags=["analytics"])


@router.get("/analytics/traces")
async def get_analytics_traces(
    limit: int = Query(default=100, ge=1, le=500),
) -> dict[str, Any]:
    repo = get_repo()
    return await maybe_await(repo.query_traces(limit=limit))


@router.get("/analytics/ocel")
async def get_analytics_ocel(
    case_id: str | None = Query(default=None, alias="caseId"),
    limit: int = Query(default=200, ge=1, le=1000),
) -> dict[str, Any]:
    repo = get_repo()
    events = await maybe_await(repo.query_ocel(case_id=case_id, limit=limit))
    return {
        "caseId": case_id,
        "count": len(events),
        "events": events,
    }


@router.get("/analytics/facts")
async def get_analytics_facts(
    subject_id: str | None = Query(default=None, alias="subjectId"),
    include_disputed: bool = Query(default=True, alias="includeDisputed"),
    limit: int = Query(default=200, ge=1, le=1000),
) -> dict[str, Any]:
    repo = get_repo()
    if subject_id:
        facts = await maybe_await(
            repo.get_facts_for_subject(subject_id, include_disputed=include_disputed)
        )
    else:
        facts = await maybe_await(repo.list_all_facts(limit=limit))
    return {
        "subjectId": subject_id,
        "count": len(facts),
        "facts": [f.model_dump(by_alias=True) for f in facts],
    }


@router.get("/analytics/sweep")
async def get_analytics_sweep() -> dict[str, Any]:
    """Deterministic operational anomaly sweep (cleaner overlaps, critical locks, disputed facts, open cases)."""
    repo = get_repo()
    findings: list[dict[str, Any]] = []

    # 1. Critical battery / offline smart locks (J01)
    locks = await maybe_await(repo.list_smart_locks())
    for lk in locks:
        if (lk.battery_level is not None and lk.battery_level <= 15) or lk.status.lower() != "online":
            findings.append(
                {
                    "id": f"sweep-lock-{lk.resource_id}",
                    "join": "J01_lock_health",
                    "severity": "urgent" if (lk.battery_level or 0) <= 10 else "high",
                    "resourceId": lk.resource_id,
                    "unitResourceId": lk.unit_resource_id,
                    "summary": (
                        f"Smart lock '{lk.name}' status={lk.status}, battery={lk.battery_level}%"
                    ),
                }
            )

    # 2. Cleaner double-bookings on same date + scheduled time (J04)
    jobs = await maybe_await(repo.list_jobs())
    by_assignee_slot: dict[tuple[str, str, str], list[Any]] = defaultdict(list)
    for job in jobs:
        if job.status in ("finished", "cancelled"):
            continue
        if job.scheduled_date and job.scheduled_time:
            for person in job.assignees:
                by_assignee_slot[(person, job.scheduled_date, job.scheduled_time)].append(job)
    for (person, sdate, stime), group in by_assignee_slot.items():
        if len(group) > 1:
            findings.append(
                {
                    "id": f"sweep-overlap-{person}-{sdate}-{stime}",
                    "join": "J04_cleaner_overlap",
                    "severity": "high",
                    "assignee": person,
                    "scheduledDate": sdate,
                    "scheduledTime": stime,
                    "jobIds": [j.job_id for j in group],
                    "summary": (
                        f"Cleaner '{person}' double-booked at {sdate} {stime} "
                        f"across jobs {[j.job_id for j in group]}"
                    ),
                }
            )

    # 3. Disputed bi-temporal facts (K-contradictions)
    all_facts = await maybe_await(repo.list_all_facts(limit=500))
    for fact in all_facts:
        if fact.status == "disputed":
            findings.append(
                {
                    "id": f"sweep-fact-{fact.fact_id}",
                    "join": "J08_disputed_fact",
                    "severity": "medium",
                    "subjectId": fact.subject_id,
                    "attribute": fact.attribute,
                    "summary": f"Disputed fact on {fact.subject_id}.{fact.attribute}: {fact.value}",
                }
            )

    # 4. Out-of-order unit amenities
    units = await maybe_await(repo.list_units())
    for unit in units:
        for am in unit.amenities:
            if am.status.lower() in ("out_of_order", "broken", "unavailable"):
                findings.append(
                    {
                        "id": f"sweep-amenity-{unit.resource_id}-{am.name}",
                        "join": "J05_amenity_fault",
                        "severity": "medium",
                        "unitResourceId": unit.resource_id,
                        "summary": f"{unit.name}: amenity '{am.name}' is {am.status}",
                    }
                )

    return {
        "sweptAt": utc_now_iso(),
        "totalFindings": len(findings),
        "findings": findings,
    }
