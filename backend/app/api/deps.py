"""Shared API plumbing: the services dependency, the error envelope and list paging."""

import base64
import json
from typing import Any

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse

from app.services import Services


def get_services(request: Request) -> Services:
    return request.app.state.services


class ApiError(HTTPException):
    def __init__(self, status: int, code: str, message: str, details: dict[str, Any] | None = None):
        super().__init__(
            status, detail={"code": code, "message": message, "details": details or {}}
        )


def error_response(
    status: int, code: str, message: str, details: dict | None = None
) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        content={"error": {"code": code, "message": message, "details": details or {}}},
    )


def page(items: list[Any], limit: int, cursor: str | None) -> dict[str, Any]:
    """``{"items": [...], "next_cursor": ...}`` with an opaque offset cursor (section 24.1)."""
    start = decode_cursor(cursor)
    chunk = items[start : start + limit]
    nxt = start + limit
    return {"items": chunk, "next_cursor": encode_cursor(nxt) if nxt < len(items) else None}


def encode_cursor(offset: int) -> str:
    return base64.urlsafe_b64encode(json.dumps({"o": offset}).encode()).decode()


def decode_cursor(cursor: str | None) -> int:
    if not cursor:
        return 0
    try:
        return int(json.loads(base64.urlsafe_b64decode(cursor.encode()))["o"])
    except (ValueError, KeyError, TypeError) as exc:
        raise ApiError(400, "bad_cursor", "Cursor is not valid") from exc


def jsonable(row: Any) -> Any:
    """Rows and dicts to JSON-safe values (dates as ISO strings, decimals as floats)."""
    from datetime import date, datetime, time
    from decimal import Decimal

    if row is None:
        return None
    if isinstance(row, dict) or hasattr(row, "keys"):
        return {k: jsonable(row[k]) for k in row.keys()}
    if isinstance(row, list | tuple):
        return [jsonable(v) for v in row]
    if isinstance(row, datetime):
        from app.timeutil import format_utc

        return format_utc(row)
    if isinstance(row, date | time):
        return row.isoformat()
    if isinstance(row, Decimal):
        return float(row)
    if hasattr(row, "lower") and hasattr(row, "upper") and hasattr(row, "bounds"):
        return {"from": jsonable(row.lower), "to": jsonable(row.upper)}
    return row


async def require_permission(
    services: Services,
    claims: Any,
    action: str,
    resource: dict | None = None,
    context: dict | None = None,
) -> None:
    """Every user action that changes something asks the permission port (section 24.1)."""
    from app.ports.permission import PermissionUnavailable

    try:
        answer = await services.permission.check(
            claims.actor(), action, resource or {}, context or {}
        )
    except PermissionUnavailable as exc:
        raise ApiError(
            503, "permission_unavailable", "The permission service is unreachable"
        ) from exc
    if answer.decision == "deny":
        raise ApiError(403, "not_permitted", answer.reason or "Not permitted")
