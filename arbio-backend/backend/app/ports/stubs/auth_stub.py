from __future__ import annotations

from collections.abc import Mapping

from backend.app.identity.claims import (
    ActorClaims,
    _claims_from_jwt_payload,
    claims_from_headers,
    decode_bearer_token,
)


class AuthStub:
    """Local dev/test AuthPort implementation supporting X-Actor-* headers and JWT decoding."""

    def __init__(self, *, jwt_secret: str | None = None) -> None:
        self._jwt_secret = jwt_secret

    async def authenticate(
        self,
        *,
        authorization: str | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> ActorClaims:
        merged: dict[str, str] = dict(headers) if headers else {}
        if authorization and not any(k.lower() == "authorization" for k in merged):
            merged["Authorization"] = authorization
        return claims_from_headers(merged, jwt_secret=self._jwt_secret)

    async def verify_token(self, token: str) -> ActorClaims | None:
        payload = decode_bearer_token(token, jwt_secret=self._jwt_secret)
        if payload is None:
            return None
        return _claims_from_jwt_payload(payload)
