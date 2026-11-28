from __future__ import annotations

import ipaddress
import os
import re
import socket
import time
from collections import defaultdict, deque
from typing import Any
from urllib.parse import unquote, urlparse

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import Response

from packages.config import get_settings
from packages.domain.models import AgentTrace

# Classic SQLi patterns for query parameters and path segments
_SQLI_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?i)\bunion\s+(?:all\s+)?select\b"),
    re.compile(r"(?i)(?:['\"]|%27|%22)\s*(?:or|and)\s+['\"]?\w+['\"]?\s*=\s*['\"]?\w+"),
    re.compile(r"(?i)\bor\s+1\s*=\s*1\b"),
    re.compile(r"(?i)(?:['\"]|%27)\s*or\s+true\b"),
    re.compile(r"(?i);\s*(?:drop|delete|truncate|alter|insert|update|exec|execute)\s+"),
    re.compile(r"(?i)\b(?:waitfor\s+delay|pg_sleep|sleep|benchmark)\s*\("),
    re.compile(r"(?i)(?:['\"]|%27)\s*;\s*--"),
    re.compile(r"(?i)\bselect\b.+\bfrom\b.+\bwhere\b"),
)

# Path traversal / LFI patterns
_TRAVERSAL_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?i)(?:\.\./|\.\.\\|/\.{2}$|\\\.{2}$)"),
    re.compile(r"(?i)(?:%2e%2e|%252e%252e|%c0%ae%c0%ae)"),
    re.compile(r"(?i)(?:/etc/passwd|/etc/shadow|/proc/self|win\.ini)"),
    re.compile(r"\x00"),
)

_WRITE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})

_BLOCKED_HOSTNAMES = frozenset(
    {
        "localhost",
        "localhost.localdomain",
        "ip6-localhost",
        "ip6-loopback",
        "metadata.google.internal",
        "metadata",
        "169.254.169.254",
    }
)


def _is_unsafe_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return bool(
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
    )


def validate_safe_external_url(url: str, *, resolve_dns: bool = False) -> str:
    """Validate an external URL against SSRF (blocks localhost, private,
    link-local, metadata, and non-HTTP(S) schemes).

    Raises ``ValueError`` with an explicit ``ssrf_blocked:`` prefix if unsafe.
    """
    if not url or not isinstance(url, str):
        raise ValueError("ssrf_blocked: empty URL")

    parsed = urlparse(url.strip())
    if parsed.scheme not in ("http", "https"):
        raise ValueError(f"ssrf_blocked: disallowed scheme '{parsed.scheme}'")

    hostname = (parsed.hostname or "").strip().lower().rstrip(".")
    if not hostname:
        raise ValueError("ssrf_blocked: missing hostname")

    if (
        hostname in _BLOCKED_HOSTNAMES
        or hostname.endswith(".localhost")
        or hostname.endswith(".local")
        or hostname.endswith(".internal")
    ):
        raise ValueError(f"ssrf_blocked: blocked hostname '{hostname}'")

    try:
        ip_obj = ipaddress.ip_address(hostname)
        if _is_unsafe_ip(ip_obj):
            raise ValueError(f"ssrf_blocked: private or reserved IP '{hostname}'")
    except ValueError as exc:
        if str(exc).startswith("ssrf_blocked:"):
            raise
        # Hostname is a domain name, not an IP literal.
        if resolve_dns:
            try:
                infos = socket.getaddrinfo(hostname, parsed.port or 443, proto=socket.IPPROTO_TCP)
                for info in infos:
                    addr_str = info[4][0]
                    resolved_ip = ipaddress.ip_address(addr_str)
                    if _is_unsafe_ip(resolved_ip):
                        raise ValueError(
                            f"ssrf_blocked: hostname '{hostname}' resolves to unsafe IP '{addr_str}'"
                        )
            except socket.gaierror:
                pass

    return url.strip()


def _decode_twice(value: str) -> str:
    once = unquote(value)
    return unquote(once)


def detect_sqli(target: str) -> bool:
    if not target:
        return False
    decoded = _decode_twice(target)
    for candidate in (target, decoded):
        for pat in _SQLI_PATTERNS:
            if pat.search(candidate):
                return True
    return False


def detect_path_traversal(target: str) -> bool:
    if not target:
        return False
    decoded = _decode_twice(target)
    for candidate in (target, decoded):
        for pat in _TRAVERSAL_PATTERNS:
            if pat.search(candidate):
                return True
    return False


def is_safe_upload_filename(filename: str) -> bool:
    if not filename or "\x00" in filename:
        return False
    if "/" in filename or "\\" in filename or ".." in filename:
        return False
    if detect_path_traversal(filename):
        return False
    return True


async def _record_blocked_probe(rule: str, path: str, client_ip: str) -> None:
    try:
        from packages.storage.repository import get_repository

        repo = get_repository()
        trace = AgentTrace(
            provider="aikido_zen",
            model="aikido-zen-python",
            operation=f"blocked_{rule}",
            frame_outcome="aikido_blocked",
            decision_concept=f"{rule}:{path[:80]}@{client_ip}",
        )
        log_fn = getattr(repo, "log_trace", None) or getattr(repo, "append_trace", None)
        if log_fn is not None:
            res = log_fn(trace)
            if hasattr(res, "__await__"):
                await res
    except Exception:
        # Never fail a security block response due to telemetry issues.
        return


class AikidoSecurityMiddleware(BaseHTTPMiddleware):
    """Aikido-style runtime security middleware for Baton FastAPI server.

    Provides:
    - SQL injection detection on query parameters and path segments
    - Path traversal detection on raw & decoded paths/queries
    - Per-IP sliding-window rate limiting on write/call endpoints
    - Hardened HTTP security headers on every response
    - ClickHouse ``baton_agent_traces`` telemetry for blocked probes
    """

    def __init__(
        self,
        app: Any,
        *,
        rate_limit_max_requests: int | None = None,
        rate_limit_window_sec: int = 60,
    ) -> None:
        super().__init__(app)
        env_limit = os.getenv("BATON_RATE_LIMIT_MAX")
        if rate_limit_max_requests is not None:
            self.rate_limit_max_requests = rate_limit_max_requests
        elif env_limit and env_limit.isdigit():
            self.rate_limit_max_requests = int(env_limit)
        else:
            self.rate_limit_max_requests = 300
        self.rate_limit_window_sec = rate_limit_window_sec
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def _apply_security_headers(self, response: Response) -> Response:
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["X-Baton-Firewall"] = "aikido-zen-python"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        return response

    def _check_rate_limit(self, client_ip: str) -> tuple[bool, int]:
        now = time.monotonic()
        cutoff = now - self.rate_limit_window_sec
        bucket = self._hits[client_ip]
        while bucket and bucket[0] < cutoff:
            bucket.popleft()
        if len(bucket) >= self.rate_limit_max_requests:
            retry_after = max(1, int(self.rate_limit_window_sec - (now - bucket[0])))
            return False, retry_after
        bucket.append(now)
        return True, 0

    def reset_rate_limits(self) -> None:
        self._hits.clear()

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        settings = get_settings()
        client_ip = request.client.host if request.client else "unknown"

        raw_path_bytes = request.scope.get("raw_path") or b""
        raw_path = raw_path_bytes.decode("latin-1", errors="ignore") if raw_path_bytes else request.url.path
        query_string = request.url.query or ""

        # 1. Path traversal guard (raw + decoded path and query)
        if detect_path_traversal(raw_path) or detect_path_traversal(request.url.path) or detect_path_traversal(query_string):
            await _record_blocked_probe("path_traversal", request.url.path, client_ip)
            if settings.aikido_block:
                return self._apply_security_headers(
                    JSONResponse(
                        status_code=403,
                        content={
                            "error": "blocked_by_security_firewall",
                            "rule": "path_traversal",
                            "message": "Path traversal attempt blocked by Baton Aikido runtime firewall.",
                        },
                    )
                )

        # 2. SQL injection guard on path segments and query parameters
        sqli_hit = detect_sqli(raw_path) or detect_sqli(request.url.path) or detect_sqli(query_string)
        if not sqli_hit and request.query_params:
            for k, v in request.query_params.multi_items():
                if detect_sqli(k) or detect_sqli(v):
                    sqli_hit = True
                    break

        if sqli_hit:
            await _record_blocked_probe("sqli", request.url.path, client_ip)
            if settings.aikido_block:
                return self._apply_security_headers(
                    JSONResponse(
                        status_code=403,
                        content={
                            "error": "blocked_by_security_firewall",
                            "rule": "sqli",
                            "message": "SQL injection pattern blocked by Baton Aikido runtime firewall.",
                        },
                    )
                )

        # 3. Sliding-window rate limiting on write/call endpoints
        if request.method in _WRITE_METHODS:
            allowed, retry_after = self._check_rate_limit(client_ip)
            if not allowed:
                await _record_blocked_probe("rate_limit", request.url.path, client_ip)
                resp = JSONResponse(
                    status_code=429,
                    content={
                        "error": "rate_limit_exceeded",
                        "rule": "rate_limit",
                        "retryAfterSec": retry_after,
                    },
                )
                resp.headers["Retry-After"] = str(retry_after)
                return self._apply_security_headers(resp)

        response = await call_next(request)
        return self._apply_security_headers(response)
