from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import Field

from apps.api.deps import get_repo, maybe_await
from backend.app.clock import advance as clock_advance
from backend.app.clock import clock as sim_clock
from backend.app.clock import freeze as clock_freeze
from backend.app.clock import reset as clock_reset
from packages.domain.models import CamelModel

router = APIRouter(tags=["sim"])


class ClockFreezeBody(CamelModel):
    at: str = Field(
        ...,
        description="ISO-8601 timestamp to freeze the simulated clock at (e.g. '2026-11-28T10:00:00+01:00').",
    )


class ClockAdvanceBody(CamelModel):
    minutes: float = Field(default=0.0, ge=-10080.0, le=10080.0)
    seconds: float = Field(default=0.0, ge=-604800.0, le=604800.0)
    hours: float = Field(default=0.0, ge=-168.0, le=168.0)


@router.get("/sim/clock")
async def get_sim_clock() -> dict[str, Any]:
    """Inspect current dual-control simulated/wall clock state."""
    return sim_clock.status()


@router.post("/sim/clock/freeze")
async def freeze_sim_clock(payload: ClockFreezeBody) -> dict[str, Any]:
    """Freeze the simulated clock at a deterministic ISO-8601 timestamp."""
    try:
        clock_freeze(payload.at)
    except (TypeError, ValueError) as exc:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid ISO-8601 timestamp '{payload.at}': {exc}",
        )
    return sim_clock.status()


@router.post("/sim/clock/advance")
async def advance_sim_clock(payload: ClockAdvanceBody) -> dict[str, Any]:
    """Advance the simulated clock forward (or backward) by minutes/seconds/hours."""
    if payload.minutes == 0.0 and payload.seconds == 0.0 and payload.hours == 0.0:
        raise HTTPException(
            status_code=400,
            detail="Provide a non-zero 'minutes', 'seconds', or 'hours' value to advance the clock.",
        )
    clock_advance(
        minutes=payload.minutes,
        seconds=payload.seconds,
        hours=payload.hours,
    )
    return sim_clock.status()


@router.post("/sim/clock/reset")
async def reset_sim_clock() -> dict[str, Any]:
    """Reset the simulated clock back to live wall-clock UTC time."""
    clock_reset()
    return sim_clock.status()


@router.get("/sim/situations")
async def list_sim_situations() -> dict[str, Any]:
    """Return all replayable Arbio operational situations enriched with linked case status."""
    repo = get_repo()
    situations = await maybe_await(repo.list_situations())
    cases = await maybe_await(repo.list_cases())

    cases_by_sit: dict[str, list[dict[str, Any]]] = {}
    for c in cases:
        if c.situation_id:
            cases_by_sit.setdefault(c.situation_id, []).append(
                {
                    "id": c.id,
                    "title": c.title,
                    "priority": c.priority,
                    "status": c.status,
                    "replayedCount": c.replayed_count,
                    "updatedAt": c.updated_at,
                }
            )

    items = []
    for sit in situations:
        dumped = sit.model_dump(by_alias=True)
        dumped["linkedCases"] = cases_by_sit.get(sit.id, [])
        items.append(dumped)

    return {
        "clock": sim_clock.status(),
        "count": len(items),
        "situations": items,
    }
