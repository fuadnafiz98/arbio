from __future__ import annotations

from services.interceptor.outbound import OutboundInterceptor
from services.interceptor.vault_guard import (
    KNOWN_SECRET_PATTERNS,
    REDACTED_TOKEN,
    VAULT_HANDLE_RE,
    collect_repo_secrets,
    contains_raw_secret,
    contains_spoken_code_or_vault_handle,
    find_vault_handles,
    resolve_vault_handles_for_egress,
    scrub_object_for_log,
    scrub_secrets_for_prompt,
)

__all__ = [
    "KNOWN_SECRET_PATTERNS",
    "REDACTED_TOKEN",
    "VAULT_HANDLE_RE",
    "OutboundInterceptor",
    "collect_repo_secrets",
    "contains_raw_secret",
    "contains_spoken_code_or_vault_handle",
    "find_vault_handles",
    "resolve_vault_handles_for_egress",
    "scrub_object_for_log",
    "scrub_secrets_for_prompt",
]
