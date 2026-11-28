from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field

from backend.app.identity.claims import ActorClaims


class PermissionDecision(BaseModel):
    """Structured authorization decision returned by PermissionPort implementations."""

    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    allowed: bool
    reason: str = ""
    rule: str | None = None
    requires_owner_approval: bool = False
    requires_entry_consent: bool = False
    ceiling_eur: float | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


@runtime_checkable
class PermissionPort(Protocol):
    """Port interface for operational policy, spend ceiling, and owner boundary checks."""

    async def can_execute_action(
        self,
        claims: ActorClaims,
        action: str,
        *,
        context: dict[str, Any] | None = None,
    ) -> PermissionDecision:
        """Check whether an actor is allowed to execute the named operational action."""
        ...

    async def can_message_owner(
        self,
        claims: ActorClaims,
        *,
        owner_id: str | None = None,
    ) -> PermissionDecision:
        """Check HR8/T22 owner messaging authorization."""
        ...

    async def check_spend_ceiling(
        self,
        claims: ActorClaims,
        amount_eur: float,
        *,
        property_id: str | None = None,
        unit_id: str | None = None,
        cumulative_spend_eur: float = 0.0,
    ) -> PermissionDecision:
        """Validate spend against team ceiling and owner call-before-repair thresholds."""
        ...

    async def get_owner_rule(
        self,
        *,
        property_id: str | None = None,
        unit_id: str | None = None,
        owner_id: str | None = None,
    ) -> dict[str, Any] | None:
        """Look up the authoritative owner policy rule by property, unit, or owner ID."""
        ...
