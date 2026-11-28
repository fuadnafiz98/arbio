"""Claims of the caller (plan section 24.1).

``AUTH_MODE=dev`` reads them as JSON from the ``X-Dev-Actor`` header, set by the
frontend's persona switcher. Anyone can be anyone in this mode; it is for the demo
only. ``AUTH_MODE=jwt`` asks the auth port to check a bearer token.
"""

import json
from typing import Annotated, Literal

from fastapi import Depends, HTTPException, Request
from pydantic import BaseModel, ValidationError

Role = Literal["guest", "admin", "vendor", "property_manager", "service"]


class Claims(BaseModel):
    role: Role
    sub: str
    name: str | None = None
    reservation_ids: list[str] = []
    verified: bool = False
    team: str | None = None
    vendor_id: int | None = None
    worker_id: int | None = None
    property_ids: list[str] = []
    step_up: bool = False
    language: str | None = None

    def actor(self) -> dict:
        """The actor block sent to the permission port."""
        return {"type": "user", "sub": self.sub, "role": self.role, "team": self.team}

    def as_decider(self) -> dict:
        return self.model_dump()


def _error(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status, detail={"code": code, "message": message})


async def current_claims(request: Request) -> Claims:
    services = request.app.state.services
    if services.settings.auth_mode == "dev":
        raw = request.headers.get("X-Dev-Actor") or request.query_params.get("dev_actor")
        if not raw:
            raise _error(401, "no_identity", "Set the X-Dev-Actor header")
        try:
            return Claims.model_validate(json.loads(raw))
        except (ValueError, ValidationError) as exc:
            raise _error(401, "bad_identity", "X-Dev-Actor is not valid claims JSON") from exc
    auth = request.headers.get("Authorization", "")
    if not auth.startswith("Bearer "):
        raise _error(401, "no_identity", "Bearer token required")
    try:
        return Claims.model_validate(await services.auth.claims_from_token(auth[7:]))
    except (PermissionError, ValidationError) as exc:
        raise _error(401, "bad_token", "Token rejected") from exc


def require(*roles: str):
    async def dependency(claims: Annotated[Claims, Depends(current_claims)]) -> Claims:
        if claims.role not in roles:
            raise _error(403, "wrong_role", f"Requires role {' or '.join(roles)}")
        return claims

    return dependency


ADMIN = require("admin")
GUEST = require("guest")
VENDOR = require("vendor")
PROPERTY = require("property_manager")
ADMIN_OR_SERVICE = require("admin", "service")
