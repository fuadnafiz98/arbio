from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from collections.abc import Mapping
from typing import Any, Literal

from fastapi import Request
from pydantic import BaseModel, ConfigDict, Field

from backend.app.settings import get_jwt_secret

ActorRole = Literal["guest", "admin", "vendor", "property", "system"]

_VALID_ROLES: frozenset[str] = frozenset({"guest", "admin", "vendor", "property", "system"})

_ROLE_ALIASES: dict[str, ActorRole] = {
    "guest": "guest",
    "admin": "admin",
    "staff": "admin",
    "operator": "admin",
    "pm": "admin",
    "vendor": "vendor",
    "partner": "vendor",
    "technician": "vendor",
    "cleaner": "vendor",
    "property": "property",
    "owner": "property",
    "landlord": "property",
    "system": "system",
    "agent": "system",
}


class ActorClaims(BaseModel):
    """Normalized identity claims for an HTTP request or internal actor."""

    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    actor_id: str = "dev-admin"
    role: ActorRole = "admin"
    name: str = "Operations Admin"
    team: str | None = None
    reservation_id: str | None = None
    owner_id: str | None = None
    vendor_name: str | None = None
    scopes: list[str] = Field(default_factory=list)

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"

    @property
    def is_system(self) -> bool:
        return self.role == "system"

    @property
    def is_guest(self) -> bool:
        return self.role == "guest"

    @property
    def is_vendor(self) -> bool:
        return self.role == "vendor"

    @property
    def is_property(self) -> bool:
        return self.role == "property"


def _b64url_decode(segment: str) -> bytes:
    padded = segment + "=" * ((4 - len(segment) % 4) % 4)
    return base64.urlsafe_b64decode(padded.encode("ascii"))


def _normalize_role(raw: Any, default: ActorRole = "admin") -> ActorRole:
    if not isinstance(raw, str):
        return default
    cleaned = raw.strip().lower()
    if cleaned in _VALID_ROLES:
        return cleaned  # type: ignore[return-value]
    return _ROLE_ALIASES.get(cleaned, default)


def _normalize_scopes(raw: Any) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, list):
        return [str(item).strip() for item in raw if str(item).strip()]
    if isinstance(raw, str):
        # Accept comma- or space-separated scopes
        parts = raw.replace(",", " ").split()
        return [p.strip() for p in parts if p.strip()]
    return []


def decode_bearer_token(token: str, *, jwt_secret: str | None = None) -> dict[str, Any] | None:
    """Decode a JWT Bearer token safely without crashing on malformed input.

    When ``jwt_secret`` is non-empty (or ``JWT_SECRET`` env var is configured),
    verifies an HS256 HMAC signature and checks ``exp``. In dev mode without a
    secret, decodes the payload segment directly so local dev JWTs work cleanly.
    """
    if not token or not isinstance(token, str):
        return None
    raw_token = token.strip()
    if raw_token.lower().startswith("bearer "):
        raw_token = raw_token[7:].strip()
    parts = raw_token.split(".")
    if len(parts) != 3:
        return None

    header_b64, payload_b64, sig_b64 = parts
    try:
        header = json.loads(_b64url_decode(header_b64).decode("utf-8"))
        payload = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
    except Exception:
        return None

    if not isinstance(header, dict) or not isinstance(payload, dict):
        return None

    secret = get_jwt_secret() if jwt_secret is None else jwt_secret.strip()
    if secret:
        alg = str(header.get("alg", "")).upper()
        if alg != "HS256":
            return None
        signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
        expected_sig = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
        try:
            actual_sig = _b64url_decode(sig_b64)
        except Exception:
            return None
        if not hmac.compare_digest(expected_sig, actual_sig):
            return None

    exp = payload.get("exp")
    if isinstance(exp, (int, float)) and exp < time.time():
        return None

    return payload


def _claims_from_jwt_payload(payload: dict[str, Any]) -> ActorClaims:
    role = _normalize_role(payload.get("role") or payload.get("actor_role"), default="admin")
    actor_id = str(payload.get("sub") or payload.get("actor_id") or payload.get("actorId") or f"{role}-jwt")
    name = str(payload.get("name") or payload.get("actor_name") or payload.get("actorName") or actor_id)
    team_val = payload.get("team") or payload.get("actor_team") or payload.get("actorTeam")
    reservation_val = payload.get("reservation_id") or payload.get("reservationId")
    owner_val = payload.get("owner_id") or payload.get("ownerId")
    vendor_val = payload.get("vendor_name") or payload.get("vendorName")
    scopes = _normalize_scopes(payload.get("scopes") or payload.get("scope"))

    return ActorClaims(
        actor_id=actor_id,
        role=role,
        name=name,
        team=str(team_val).strip() if team_val else None,
        reservation_id=str(reservation_val).strip() if reservation_val else None,
        owner_id=str(owner_val).strip() if owner_val else None,
        vendor_name=str(vendor_val).strip() if vendor_val else None,
        scopes=scopes,
    )


def _header_get(headers: Mapping[str, str], name: str) -> str | None:
    target = name.lower()
    for k, v in headers.items():
        if k.lower() == target:
            cleaned = v.strip()
            return cleaned or None
    return None


def claims_from_headers(
    headers: Mapping[str, str],
    *,
    jwt_secret: str | None = None,
) -> ActorClaims:
    """Build ActorClaims from HTTP headers (dev X-Actor-* headers or Bearer JWT).

    Falls back to a default dev admin identity when no headers or Bearer token
    are supplied so existing UI flows and tests continue seamlessly.
    """
    x_actor_id = _header_get(headers, "X-Actor-Id")
    x_actor_role = _header_get(headers, "X-Actor-Role")
    x_actor_team = _header_get(headers, "X-Actor-Team")
    x_actor_name = _header_get(headers, "X-Actor-Name")
    x_reservation_id = _header_get(headers, "X-Reservation-Id")
    x_owner_id = _header_get(headers, "X-Owner-Id")
    x_vendor_name = _header_get(headers, "X-Vendor-Name")
    x_scopes = _header_get(headers, "X-Actor-Scopes")
    authorization = _header_get(headers, "Authorization")

    has_dev_headers = any(
        val is not None
        for val in (
            x_actor_id,
            x_actor_role,
            x_actor_team,
            x_actor_name,
            x_reservation_id,
            x_owner_id,
            x_vendor_name,
            x_scopes,
        )
    )

    base_claims: ActorClaims | None = None
    if authorization and authorization.lower().startswith("bearer "):
        payload = decode_bearer_token(authorization, jwt_secret=jwt_secret)
        if payload is not None:
            base_claims = _claims_from_jwt_payload(payload)

    if not has_dev_headers:
        if base_claims is not None:
            return base_claims
        return ActorClaims(
            actor_id="dev-admin",
            role="admin",
            name="Operations Admin",
            team="property_management_de",
            scopes=["*"],
        )

    role: ActorRole = (
        _normalize_role(x_actor_role, default=base_claims.role if base_claims else "admin")
        if x_actor_role is not None
        else (
            base_claims.role
            if base_claims is not None
            else (
                "guest"
                if x_reservation_id
                else "property"
                if x_owner_id
                else "vendor"
                if x_vendor_name
                else "admin"
            )
        )
    )

    actor_id = (
        x_actor_id
        or (base_claims.actor_id if base_claims else None)
        or (x_owner_id if role == "property" else None)
        or (x_reservation_id if role == "guest" else None)
        or (x_vendor_name if role == "vendor" else None)
        or f"dev-{role}"
    )
    name = (
        x_actor_name
        or (base_claims.name if base_claims else None)
        or x_vendor_name
        or actor_id
    )
    team = x_actor_team if x_actor_team is not None else (base_claims.team if base_claims else None)
    reservation_id = (
        x_reservation_id
        if x_reservation_id is not None
        else (base_claims.reservation_id if base_claims else None)
    )
    owner_id = (
        x_owner_id if x_owner_id is not None else (base_claims.owner_id if base_claims else None)
    )
    vendor_name = (
        x_vendor_name
        if x_vendor_name is not None
        else (base_claims.vendor_name if base_claims else None)
    )
    scopes = (
        _normalize_scopes(x_scopes)
        if x_scopes is not None
        else (list(base_claims.scopes) if base_claims else [])
    )

    return ActorClaims(
        actor_id=actor_id,
        role=role,
        name=name,
        team=team,
        reservation_id=reservation_id,
        owner_id=owner_id,
        vendor_name=vendor_name,
        scopes=scopes,
    )


async def extract_actor_claims(request: Request) -> ActorClaims:
    """FastAPI dependency that extracts normalized ActorClaims from the incoming request."""
    return claims_from_headers(request.headers)
