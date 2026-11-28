from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

from packages.domain.models import utc_now_iso


@dataclass(frozen=True)
class SharedCauseMerge:
    """Proposal to merge multiple reservation cases sharing a root cause (e.g. building outage)."""

    merge_id: str
    root_cause: str
    scope: Literal["building", "property", "multi"]
    source_case_ids: list[str] = field(default_factory=list)
    target_case_id: str | None = None
    confidence: float = 0.0
    created_at: str = field(default_factory=utc_now_iso)


@dataclass(frozen=True)
class ConflictArbitration:
    """Result of arbitrating scarce replacement flats or conflicting calendar holds."""

    arbitration_id: str
    unit_resource_id: str
    winning_case_id: str
    deferred_case_ids: list[str] = field(default_factory=list)
    hold_id: str | None = None
    rationale: str = ""
    decided_at: str = field(default_factory=utc_now_iso)


class CoordinatorPort(Protocol):
    """Milestone 2 port for shared-cause merging, scarce-flat arbitration, and Day Planner calls."""

    async def detect_shared_causes(self, case_ids: list[str]) -> list[SharedCauseMerge]: ...

    async def arbitrate_replacement_unit(
        self,
        *,
        candidate_unit_id: str,
        competing_case_ids: list[str],
        constraints: dict[str, Any] | None = None,
    ) -> ConflictArbitration | None: ...


class StubCoordinator:
    """No-op Milestone 2 stub ready for drop-in replacement."""

    async def detect_shared_causes(self, case_ids: list[str]) -> list[SharedCauseMerge]:
        return []

    async def arbitrate_replacement_unit(
        self,
        *,
        candidate_unit_id: str,
        competing_case_ids: list[str],
        constraints: dict[str, Any] | None = None,
    ) -> ConflictArbitration | None:
        return None


__all__ = [
    "ConflictArbitration",
    "CoordinatorPort",
    "SharedCauseMerge",
    "StubCoordinator",
]
