from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import httpx

from apps.api.security import validate_safe_external_url
from backend.app.identity.claims import ActorClaims
from backend.app.settings import get_auth_service_url


class AuthHttpClient:
    """SSRF-validated async HTTP client implementing AuthPort for an external auth service."""

    def __init__(
        self,
        base_url: str | None = None,
        *,
        timeout_sec: float = 5.0,
        service_token: str | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        raw_url = (base_url if base_url is not None else get_auth_service_url()).strip()
        validated = validate_safe_external_url(raw_url)
        self.base_url = validated.rstrip("/")
        self.timeout_sec = timeout_sec
        self._service_token = service_token
        self._external_client = client is not None
        self._client = client or httpx.AsyncClient(
            base_url=self.base_url,
            timeout=httpx.Timeout(timeout_sec),
            follow_redirects=False,
        )

    def _build_headers(
        self,
        *,
        authorization: str | None = None,
        extra_headers: Mapping[str, str] | None = None,
    ) -> dict[str, str]:
        req_headers: dict[str, str] = {"Accept": "application/json"}
        if self._service_token:
            req_headers["X-Service-Token"] = self._service_token
        if authorization:
            req_headers["Authorization"] = authorization
        if extra_headers:
            for key, val in extra_headers.items():
                if key.lower().startswith("x-actor-") or key.lower() in {
                    "x-reservation-id",
                    "x-owner-id",
                    "x-vendor-name",
                    "authorization",
                }:
                    req_headers[key] = val
        return req_headers

    async def authenticate(
        self,
        *,
        authorization: str | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> ActorClaims:
        url = f"{self.base_url}/v1/auth/authenticate"
        validate_safe_external_url(url)
        req_headers = self._build_headers(authorization=authorization, extra_headers=headers)
        resp = await self._client.post(url, headers=req_headers)
        resp.raise_for_status()
        data: dict[str, Any] = resp.json()
        return ActorClaims.model_validate(data)

    async def verify_token(self, token: str) -> ActorClaims | None:
        if not token or not token.strip():
            return None
        url = f"{self.base_url}/v1/auth/verify"
        validate_safe_external_url(url)
        raw = token.strip()
        bearer = raw if raw.lower().startswith("bearer ") else f"Bearer {raw}"
        resp = await self._client.post(
            url,
            headers=self._build_headers(authorization=bearer),
            json={"token": raw.removeprefix("Bearer ").removeprefix("bearer ").strip()},
        )
        if resp.status_code in (401, 403):
            return None
        resp.raise_for_status()
        data = resp.json()
        if not data:
            return None
        return ActorClaims.model_validate(data)

    async def aclose(self) -> None:
        if not self._external_client:
            await self._client.aclose()

    async def __aenter__(self) -> AuthHttpClient:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.aclose()
