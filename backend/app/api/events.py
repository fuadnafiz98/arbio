"""Events in (plan section 24.2): everything the agent reacts to passes through here."""

import hashlib
import hmac
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel

from app.api.deps import ApiError, get_services, jsonable, page
from app.db.models import events
from app.db.session import Row
from app.events.envelope import EventAccepted, EventIn
from app.events.queue import enqueue
from app.identity.claims import ADMIN, Claims, current_claims
from app.investigations.review import ReviewBody, ReviewError, review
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
    if body.kind == "operational_message" and not (body.text or "").strip():
        raise ApiError(422, "missing_report", "Give a plain-text operational report")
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
    return page([_event_view(row) for row in rows], limit, cursor)


def _event_view(row: Row) -> dict[str, Any]:
    return jsonable(
        {
            "id": row["id"],
            "at": row["at"],
            "kind": row["kind"],
            "source": row["source"],
            "by": row["by_name"],
            "sender_type": row["sender_type"],
            "refs": row["refs"],
            "text": row["text"],
            "status": row["status"],
            "case_ids": row["case_ids"],
            "fault_id": row["fault_id"],
            "error": (row["error"] or "")[:300] or None,
            "investigation": row["investigation"],
        }
    )


@router.get("/events/{event_id}")
async def get_event(
    event_id: int,
    services: Annotated[Services, Depends(get_services)],
    _: Annotated[Claims, Depends(ADMIN)],
) -> dict[str, Any]:
    async with services.db.tx() as tx:
        row = await tx.get(events, event_id)
    if row is None:
        raise ApiError(404, "not_found", "No such event")
    return _event_view(row)


@router.post("/events/{event_id}/investigation/review")
async def review_investigation(
    event_id: int,
    body: ReviewBody,
    services: Annotated[Services, Depends(get_services)],
    claims: Annotated[Claims, Depends(ADMIN)],
) -> dict[str, Any]:
    async with services.db.tx() as tx:
        try:
            return await review(tx, services, event_id, body, claims)
        except ReviewError as exc:
            raise ApiError(exc.status, exc.code, str(exc)) from exc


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
        event = await tx.first(tx.select(events, events.c.id == event_id).with_for_update())
        if event and (event["investigation"] or event["kind"] == "operational_message"):
            raise ApiError(
                409, "investigation_review_required", "Link this event through investigation review"
            )
        if event and event["status"] == "processing":
            raise ApiError(
                409, "event_in_progress", "Wait for the event to finish before linking it"
            )
        try:
            await link(tx, services, event_id, case_id=body.case_id, fault_id=body.fault_id)
        except LookupError as exc:
            raise ApiError(404, "not_found", f"No such {exc}") from exc
    return {"event_id": event_id, "status": "queued"}
