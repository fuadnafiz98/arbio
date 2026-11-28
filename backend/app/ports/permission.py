"""Permission port: who may do what (plan section 25.3)."""

from typing import Any, Literal, Protocol

from pydantic import BaseModel

Level = Literal["allow", "notify", "ask", "deny"]


class Approver(BaseModel):
    type: Literal["team", "property_manager", "guest"]
    ref: str


class OnShift(BaseModel):
    sub: str
    name: str
    until: str | None = None


class PermissionAnswer(BaseModel):
    decision: Level
    approver: Approver | None = None
    limits: dict[str, Any] = {}
    on_shift: list[OnShift] = []
    next_available_at: str | None = None
    undo_window_seconds: int | None = None
    reason: str | None = None
    policy_version: str = "unknown"


class DeciderAnswer(BaseModel):
    valid: bool
    reason: str | None = None
    limit_eur: float | None = None


class PropertyRules(BaseModel):
    managers: list[dict[str, str]] = []
    consent_threshold_eur: float = 300
    entry_rule: str = "announce_visits"
    preferred_contact: str | None = None


class PermissionPort(Protocol):
    mode: str

    async def check(
        self, actor: dict[str, Any], action: str, resource: dict[str, Any], context: dict[str, Any]
    ) -> PermissionAnswer: ...

    async def check_decider(
        self,
        decider: dict[str, Any],
        action: str,
        context: dict[str, Any],
        granted: dict[str, Any],
        step_up: bool,
    ) -> DeciderAnswer: ...

    async def property_rules(self, property_id: str) -> PropertyRules: ...

    async def propose_adjustment(self, body: dict[str, Any], idem_key: str) -> None: ...

    async def on_shift(self, team: str) -> tuple[list[OnShift], str | None]: ...


class PermissionUnavailable(Exception):
    """The permission service could not be reached; changing tools fail closed."""
