from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

from packages.domain.models import utc_now_iso

ReplayArm = Literal["Arm_R", "Arm_A", "Arm_B"]


@dataclass(frozen=True)
class ReplayRunConfig:
    """Configuration for a dual-control-clock 3-Arm situation replay."""

    run_id: str
    arm: ReplayArm
    situation_ids: list[str] = field(default_factory=list)
    speed_multiplier: float = 1.0
    seed: int = 42


@dataclass(frozen=True)
class ReplayRunResult:
    """Aggregated evaluation scorecard from a 3-Arm situation replay."""

    run_id: str
    arm: ReplayArm
    events_replayed: int = 0
    hard_rule_violations: int = 0
    claim_refusals: int = 0
    metrics: dict[str, Any] = field(default_factory=dict)
    completed_at: str = field(default_factory=utc_now_iso)


class ReplayEnginePort(Protocol):
    """Milestone 3 port for dual-control clock + situations.json 73-event simulator + 3-Arm eval."""

    async def run_replay(self, config: ReplayRunConfig) -> ReplayRunResult: ...


class StubReplayEngine:
    """No-op Milestone 3 stub ready for drop-in replacement."""

    async def run_replay(self, config: ReplayRunConfig) -> ReplayRunResult:
        return ReplayRunResult(run_id=config.run_id, arm=config.arm)


__all__ = [
    "ReplayArm",
    "ReplayEnginePort",
    "ReplayRunConfig",
    "ReplayRunResult",
    "StubReplayEngine",
]
