"""Server-sent events (plan section 24.13), filtered by the caller's claims.

``EventSource`` cannot set headers, so in AUTH_MODE=dev the claims may also come as
``?dev_actor=<json>``. Resume with ``Last-Event-ID``.
"""

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse

from app.api.deps import get_services
from app.events.stream import Item, visible
from app.identity.claims import Claims, current_claims
from app.services import Services

router = APIRouter(tags=["stream"])


def _frame(item: Item) -> str:
    return f"id: {item.id}\nevent: {item.type}\ndata: {json.dumps(item.body, default=str)}\n\n"


@router.get("/engine/stream")
async def stream(
    request: Request,
    services: Annotated[Services, Depends(get_services)],
    claims: Annotated[Claims, Depends(current_claims)],
    once: bool = False,
) -> StreamingResponse:
    last = request.headers.get("Last-Event-ID") or request.query_params.get("last_event_id") or "0"
    try:
        last_id = int(last)
    except ValueError:
        last_id = 0

    async def gen() -> AsyncIterator[str]:
        q = services.bus.subscribe()
        try:
            for item in services.bus.since(last_id):
                if visible(item, claims):
                    yield _frame(item)
            if once:
                return
            while not await request.is_disconnected():
                try:
                    item = await asyncio.wait_for(q.get(), timeout=15)
                except TimeoutError:
                    yield ": keep-alive\n\n"
                    continue
                if visible(item, claims):
                    yield _frame(item)
        finally:
            services.bus.unsubscribe(q)

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
