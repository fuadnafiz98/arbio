from __future__ import annotations

from collections.abc import Mapping
from typing import Protocol, runtime_checkable

from backend.app.identity.claims import ActorClaims


@runtime_checkable
class AuthPort(Protocol):
    """Port interface for authenticating callers and verifying bearer tokens."""

    async def authenticate(
        self,
        *,
        authorization: str | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> ActorClaims:
        """Resolve ActorClaims from an Authorization header and/or request headers."""
        ...

    async def verify_token(self, token: str) -> ActorClaims | None:
        """Verify a raw Bearer token and return ActorClaims, or None if invalid."""
        ...
