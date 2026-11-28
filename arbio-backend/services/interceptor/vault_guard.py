from __future__ import annotations

import inspect
import re
from collections.abc import Iterable
from typing import Any

# Hard Rule 3: Known Arbio keybox, pickup, and building-door codes that must NEVER
# appear verbatim in LLM prompts, ClickHouse OCEL events, AgentTrace rows, or voice output.
KNOWN_SECRET_PATTERNS: frozenset[str] = frozenset(
    {
        "1937",
        "2580",
        "3307",
        "8852",
        "50011",
        "4471#",
        "8124#",
        "4471",
        "8124",
    }
)

VAULT_HANDLE_RE = re.compile(r"vault:[a-zA-Z0-9_:-]+(?:\.[a-zA-Z0-9_:-]+)*")
SPOKEN_CODE_RE = re.compile(
    r"(?i)\b(?:code|pin|keybox|lockbox|keypad|passcode|door\s*code|türcode|zugangscode)\s*(?:is|ist|:|=)?\s*#?\d{4,6}#?"
)
REDACTED_TOKEN = "[REDACTED_VAULT_SECRET]"


async def _maybe_await(value: Any) -> Any:
    if inspect.isawaitable(value):
        return await value
    return value


def _build_secret_regex(secret: str) -> re.Pattern[str]:
    escaped = re.escape(secret)
    if secret.endswith("#"):
        return re.compile(rf"(?<!\d){escaped}(?![\w#])")
    if secret.isdigit():
        return re.compile(rf"(?<!\d){escaped}(?!\d)")
    return re.compile(rf"(?<!\w){escaped}(?!\w)")


def _normalize_secret_set(secrets: Iterable[str] | None) -> list[str]:
    merged: set[str] = set(KNOWN_SECRET_PATTERNS)
    if secrets:
        for s in secrets:
            val = str(s).strip()
            if len(val) >= 4:
                merged.add(val)
    # Longest first so '4471#' matches before '4471'
    return sorted(merged, key=lambda item: (-len(item), item))


def find_vault_handles(text: str) -> list[str]:
    if not text:
        return []
    return list(dict.fromkeys(VAULT_HANDLE_RE.findall(text)))


def contains_raw_secret(
    text: str,
    secrets: set[str] | frozenset[str] | Iterable[str] | None = None,
) -> list[str]:
    """Return sorted list of any raw secret values present in text (excluding vault:... handle tokens)."""
    if not text:
        return []
    # Mask vault:... handles while scanning so handle identifiers cannot cause false positives
    scan_text = VAULT_HANDLE_RE.sub("__VAULT_HANDLE__", text)
    ordered = _normalize_secret_set(secrets)
    found: list[str] = []
    matched_spans: list[tuple[int, int]] = []

    for secret in ordered:
        pattern = _build_secret_regex(secret)
        for m in pattern.finditer(scan_text):
            span = (m.start(), m.end())
            # Avoid double-reporting substring of an already matched longer secret (e.g. 4471 inside 4471#)
            if any(a <= span[0] and span[1] <= b for a, b in matched_spans):
                continue
            matched_spans.append(span)
            if secret not in found:
                found.append(secret)
    return found


def contains_spoken_code_or_vault_handle(text: str, secrets: Iterable[str] | None = None) -> list[str]:
    """Check for any raw secret, vault handle, or spoken numeric code pattern (for voice mode)."""
    findings: list[str] = []
    findings.extend(contains_raw_secret(text, secrets))
    for handle in find_vault_handles(text):
        if handle not in findings:
            findings.append(handle)
    for m in SPOKEN_CODE_RE.finditer(text or ""):
        token = m.group(0).strip()
        if token not in findings:
            findings.append(token)
    return findings


def scrub_secrets_for_prompt(
    text: str,
    secrets: set[str] | frozenset[str] | Iterable[str] | None = None,
) -> str:
    """Replace all raw secret values in text with [REDACTED_VAULT_SECRET] (guarantees T08)."""
    if not text:
        return text

    # Preserve vault:... handles verbatim while scrubbing raw secrets elsewhere
    handles: list[str] = []

    def _stash_handle(match: re.Match[str]) -> str:
        idx = len(handles)
        handles.append(match.group(0))
        return f"__BATON_VAULT_STASH_{idx}__"

    working = VAULT_HANDLE_RE.sub(_stash_handle, text)
    for secret in _normalize_secret_set(secrets):
        working = _build_secret_regex(secret).sub(REDACTED_TOKEN, working)

    for idx, handle in enumerate(handles):
        working = working.replace(f"__BATON_VAULT_STASH_{idx}__", handle)
    return working


def scrub_object_for_log(
    obj: Any,
    secrets: set[str] | frozenset[str] | Iterable[str] | None = None,
) -> Any:
    """Recursively scrub all raw secrets from strings, lists, and dicts prior to OCEL/trace logging."""
    if isinstance(obj, str):
        return scrub_secrets_for_prompt(obj, secrets)
    if isinstance(obj, dict):
        return {k: scrub_object_for_log(v, secrets) for k, v in obj.items()}
    if isinstance(obj, list):
        return [scrub_object_for_log(item, secrets) for item in obj]
    if isinstance(obj, tuple):
        return tuple(scrub_object_for_log(item, secrets) for item in obj)
    return obj


def resolve_vault_handles_for_egress(
    text: str,
    authorized_handles: dict[str, str],
) -> tuple[str, list[str]]:
    """Swap authorized vault:... handles to real secret values ONLY at final written guest egress."""
    if not text or not authorized_handles:
        return text, []

    swapped: list[str] = []

    def _replace(match: re.Match[str]) -> str:
        handle = match.group(0)
        if handle in authorized_handles:
            if handle not in swapped:
                swapped.append(handle)
            return str(authorized_handles[handle])
        return handle

    resolved = VAULT_HANDLE_RE.sub(_replace, text)
    return resolved, swapped


async def collect_repo_secrets(repo: Any) -> set[str]:
    """Fetch all vault secrets from repository and merge with KNOWN_SECRET_PATTERNS."""
    secrets: set[str] = set(KNOWN_SECRET_PATTERNS)
    if repo is None:
        return secrets
    if hasattr(repo, "get_all_secret_values"):
        try:
            vals = await _maybe_await(repo.get_all_secret_values())
            for v in vals or []:
                s = str(v).strip()
                if len(s) >= 4:
                    secrets.add(s)
        except Exception:
            pass
    return secrets
