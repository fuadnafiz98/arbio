from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

from packages.domain.models import BatonFact, utc_now_iso


@dataclass(frozen=True)
class RetentionAudit:
    """Result of GDPR Art. 9 / 90-day retention sweep over stored guest facts & media."""

    ran_at: str
    expired_fact_ids: list[str] = field(default_factory=list)
    redacted_art9_records: list[str] = field(default_factory=list)
    dry_run: bool = True


@dataclass(frozen=True)
class FactWriteReceipt:
    """Confirmation returned after writing or superseding a bi-temporal BatonFact."""

    fact_id: str
    subject_id: str
    attribute: str
    status: Literal["current", "closed", "disputed"]
    recorded_at: str = field(default_factory=utc_now_iso)


class MemoryManagerPort(Protocol):
    """Milestone 2 port for bi-temporal fact store & GDPR Art. 9 / 90-day expiry."""

    async def record_fact(self, fact: BatonFact) -> FactWriteReceipt: ...

    async def dispute_attribute(self, *, subject_id: str, attribute: str, reason: str) -> int: ...

    async def run_retention_sweep(self, *, dry_run: bool = True) -> RetentionAudit: ...


class StubMemoryManager:
    """Lightweight Milestone 2 stub backed by optional repository reference."""

    def __init__(self, repo: Any | None = None) -> None:
        self._repo = repo

    async def record_fact(self, fact: BatonFact) -> FactWriteReceipt:
        return FactWriteReceipt(
            fact_id=fact.fact_id,
            subject_id=fact.subject_id,
            attribute=fact.attribute,
            status=fact.status,
        )

    async def dispute_attribute(self, *, subject_id: str, attribute: str, reason: str) -> int:
        return 0

    async def run_retention_sweep(self, *, dry_run: bool = True) -> RetentionAudit:
        return RetentionAudit(ran_at=utc_now_iso(), dry_run=dry_run)


__all__ = [
    "FactWriteReceipt",
    "MemoryManagerPort",
    "RetentionAudit",
    "StubMemoryManager",
]
