"""Actor identity claims extraction and role-based projection scoping."""

from __future__ import annotations

from backend.app.identity.claims import (
    ActorClaims,
    ActorRole,
    claims_from_headers,
    decode_bearer_token,
    extract_actor_claims,
)
from backend.app.identity.scope import (
    can_message_owner,
    scope_cases,
    scope_conversations,
    scope_jobs,
    scope_owner_approvals,
)

__all__ = [
    "ActorClaims",
    "ActorRole",
    "can_message_owner",
    "claims_from_headers",
    "decode_bearer_token",
    "extract_actor_claims",
    "scope_cases",
    "scope_conversations",
    "scope_jobs",
    "scope_owner_approvals",
]
