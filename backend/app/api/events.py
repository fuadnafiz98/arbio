"""Events in (plan section 24.2): everything the agent reacts to passes through here."""

import hashlib
import hmac
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel

from app.api.deps import ApiError, get_services, jsonable, page
from app.db.models import events
from app.events.envelope import EventAccepted, EventIn
from app.events.queue import enqueue
from app.identity.claims import ADMIN, Claims, current_claims
from app.services import Services

router = APIRouter(tags=["events"])


async def _caller(
    request: Request, services: Annotated[Services, Depends(get_services)]
) -> Claims | None:
    """Webhooks from the out-of-scope services are signed instead of carrying claims."""
    sig = request.headers.get("X-Signature")
    if sig and services.settings.webhook_secret:
        body = await request.body()
        expected = hmac.new(
            services.settings.webhook_secret.get_secret_value().encode(), body, hashlib.sha256
        ).hexdigest()
        if not hmac.compare_digest(sig, expected):
            raise ApiError(401, "bad_signature", "Webhook signature does not match")
        return None
    claims = await current_claims(request)
    if claims.role not in ("admin", "service"):
        raise ApiError(403, "wrong_role", "Events are posted by services and admins")
    return claims


@router.post("/events", status_code=202, response_model=EventAccepted)
async def post_event(
    body: EventIn,
    response: Response,
    services: Annotated[Services, Depends(get_services)],
    _: Annotated[Claims | None, Depends(_caller)],
) -> EventAccepted:
    async with services.db.tx() as tx:
        event_id, duplicate = await enqueue(tx, services, body)
    if duplicate:
        response.status_code = 200
    return EventAccepted(
        event_id=event_id, status="duplicate" if duplicate else "queued", duplicate=duplicate
    )


@router.get("/events")
async def list_events(
    services: Annotated[Services, Depends(get_services)],
    _: Annotated[Claims, Depends(ADMIN)],
    status: str | None = None,
    kind: str | None = None,
    limit: int = 50,
    cursor: str | None = None,
) -> dict[str, Any]:
    async with services.db.tx() as tx:
        stmt = tx.select(events)
        if status:
            stmt = stmt.where(events.c.status == status)
        if kind:
            stmt = stmt.where(events.c.kind == kind)
        rows = await tx.all(stmt.order_by(events.c.at.desc(), events.c.id.desc()).limit(1000))
    items = [
        {
            "id": r["id"],
            "at": r["at"],
            "kind": r["kind"],
            "source": r["source"],
            "by": r["by_name"],
            "sender_type": r["sender_type"],
            "refs": r["refs"],
            "text": r["text"],
            "status": r["status"],
            "case_ids": r["case_ids"],
            "error": (r["error"] or "")[:300] or None,
        }
        for r in rows
    ]
    return page(jsonable(items), limit, cursor)


class LinkBody(BaseModel):
    case_id: int | None = None
    fault_id: int | None = None


@router.post("/events/{event_id}/link")
async def link_event(
    event_id: int,
    body: LinkBody,
    services: Annotated[Services, Depends(get_services)],
    _: Annotated[Claims, Depends(ADMIN)],
) -> dict[str, Any]:
    from app.routing.pipeline import link_event as link

    if not body.case_id and not body.fault_id:
        raise ApiError(422, "missing_target", "Give case_id or fault_id")
    async with services.db.tx() as tx:
        try:
            await link(tx, services, event_id, case_id=body.case_id, fault_id=body.fault_id)
        except LookupError as exc:
            raise ApiError(404, "not_found", f"No such {exc}") from exc
    return {"event_id": event_id, "status": "queued"}
