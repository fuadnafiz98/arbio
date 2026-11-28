from __future__ import annotations

from typing import Any

import httpx

from apps.api.security import validate_safe_external_url
from backend.app.identity.claims import ActorClaims
from backend.app.ports.permission import PermissionDecision
from backend.app.settings import get_permission_service_url


class PermissionHttpClient:
    """SSRF-validated async HTTP client implementing PermissionPort for a policy microservice."""

    def __init__(
        self,
        base_url: str | None = None,
        *,
        timeout_sec: float = 5.0,
        service_token: str | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        raw_url = (base_url if base_url is not None else get_permission_service_url()).strip()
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

    def _headers(self) -> dict[str, str]:
        headers = {"Accept": "application/json", "Content-Type": "application/json"}
        if self._service_token:
            headers["X-Service-Token"] = self._service_token
        return headers

    async def can_execute_action(
        self,
        claims: ActorClaims,
        action: str,
        *,
        context: dict[str, Any] | None = None,
    ) -> PermissionDecision:
        url = f"{self.base_url}/v1/permissions/action"
        validate_safe_external_url(url)
        resp = await self._client.post(
            url,
            headers=self._headers(),
            json={
                "actor": claims.model_dump(mode="json"),
                "action": action,
                "context": context or {},
            },
        )
        resp.raise_for_status()
        return PermissionDecision.model_validate(resp.json())

    async def can_message_owner(
        self,
        claims: ActorClaims,
        *,
        owner_id: str | None = None,
    ) -> PermissionDecision:
        url = f"{self.base_url}/v1/permissions/owner-message"
        validate_safe_external_url(url)
        resp = await self._client.post(
            url,
            headers=self._headers(),
            json={
                "actor": claims.model_dump(mode="json"),
                "ownerId": owner_id,
            },
        )
        resp.raise_for_status()
        return PermissionDecision.model_validate(resp.json())

    async def check_spend_ceiling(
        self,
        claims: ActorClaims,
        amount_eur: float,
        *,
        property_id: str | None = None,
        unit_id: str | None = None,
        cumulative_spend_eur: float = 0.0,
    ) -> PermissionDecision:
        url = f"{self.base_url}/v1/permissions/spend"
        validate_safe_external_url(url)
        resp = await self._client.post(
            url,
            headers=self._headers(),
            json={
                "actor": claims.model_dump(mode="json"),
                "amountEur": amount_eur,
                "propertyId": property_id,
                "unitId": unit_id,
                "cumulativeSpendEur": cumulative_spend_eur,
            },
        )
        resp.raise_for_status()
        return PermissionDecision.model_validate(resp.json())

    async def get_owner_rule(
        self,
        *,
        property_id: str | None = None,
        unit_id: str | None = None,
        owner_id: str | None = None,
    ) -> dict[str, Any] | None:
        url = f"{self.base_url}/v1/permissions/owner-rule"
        validate_safe_external_url(url)
        params: dict[str, str] = {}
        if property_id:
            params["propertyId"] = property_id
        if unit_id:
            params["unitId"] = unit_id
        if owner_id:
            params["ownerId"] = owner_id
        resp = await self._client.get(url, headers=self._headers(), params=params)
        if resp.status_code == 404:
            return None
        resp.raise_for_status()
        data = resp.json()
        return data if isinstance(data, dict) else None

    async def aclose(self) -> None:
        if not self._external_client:
            await self._client.aclose()

    async def __aenter__(self) -> PermissionHttpClient:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.aclose()
