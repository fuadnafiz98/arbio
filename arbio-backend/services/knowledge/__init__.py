from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal, Protocol

from packages.domain.models import utc_now_iso


@dataclass(frozen=True)
class KnowledgeContradiction:
    """Detected discrepancy between knowledge entries, unit fields, and field notes (K1-K8)."""

    contradiction_id: str
    rule_code: str
    subject_id: str
    attribute: str
    claim_a: str
    source_a: str
    claim_b: str
    source_b: str
    quarantined: bool = True
    detected_at: str = field(default_factory=utc_now_iso)


@dataclass(frozen=True)
class SkillUpdateProposal:
    """Structured SKILL.md / knowledge PR proposal emitted after case resolution."""

    proposal_id: str
    target_path: str
    summary: str
    diff_markdown: str
    evidence_refs: list[str] = field(default_factory=list)
    status: Literal["draft", "pending_review", "approved", "rejected"] = "draft"
    created_at: str = field(default_factory=utc_now_iso)


class KnowledgePipelinePort(Protocol):
    """Milestone 3 port for Contradiction Detector (K1-K8) and SKILL.md PR pipeline."""

    async def scan_contradictions(self, subject_id: str | None = None) -> list[KnowledgeContradiction]: ...

    async def propose_skill_update(self, case_id: str) -> SkillUpdateProposal | None: ...


class StubKnowledgePipeline:
    """No-op Milestone 3 stub ready for drop-in replacement."""

    async def scan_contradictions(self, subject_id: str | None = None) -> list[KnowledgeContradiction]:
        return []

    async def propose_skill_update(self, case_id: str) -> SkillUpdateProposal | None:
        return None


__all__ = [
    "KnowledgeContradiction",
    "KnowledgePipelinePort",
    "SkillUpdateProposal",
    "StubKnowledgePipeline",
]
