"""HTTP client for the auth service (plan section 25.2)."""

from typing import Any

import httpx

from app.ports.auth import User, Verification
from app.ports.http.base import ServiceClient


class AuthHttp:
    mode = "http"

    def __init__(self, client: ServiceClient):
        self.client = client
        self._jwks: dict[str, Any] | None = None

    async def jwks(self) -> dict[str, Any]:
        if self._jwks is None:
            self._jwks = await self.client.request("GET", "/.well-known/jwks.json")
        return self._jwks

    async def claims_from_token(self, token: str) -> dict:
        # Signature checking against the JWKS belongs with the real auth service's key
        # format; until it exists AUTH_MODE=jwt is not enabled (section 24.1).
        raise PermissionError("JWT validation is not configured")

    async def start_verification(
        self, reservation_id: str, reason: str, idem_key: str
    ) -> Verification:
        body = await self.client.request(
            "POST",
            "/verifications",
            json={"subject": {"reservation_id": reservation_id}, "reason": reason},
            idem_key=idem_key,
        )
        return Verification(**{**body, "reservation_id": reservation_id})

    async def get_verification(self, verification_id: str) -> Verification:
        return Verification(**await self.client.request("GET", f"/verifications/{verification_id}"))

    async def get_user(self, sub: str) -> User | None:
        try:
            return User(**await self.client.request("GET", f"/users/{sub}"))
        except httpx.HTTPError:
            return None


__all__ = ["AuthHttp"]
