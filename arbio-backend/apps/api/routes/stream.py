from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator

from fastapi import APIRouter, Query, Request
from fastapi.responses import StreamingResponse

from apps.api.deps import get_bus
from packages.domain.models import utc_now_iso

router = APIRouter(tags=["stream"])


def _format_sse(event_type: str, data: dict, event_id: str | None = None) -> str:
    lines: list[str] = []
    if event_id:
        lines.append(f"id: {event_id}")
    lines.append(f"event: {event_type}")
    lines.append(f"data: {json.dumps(data)}")
    return "\n".join(lines) + "\n\n"


@router.get("/stream")
async def stream_events(
    request: Request,
    replay_recent: bool = Query(default=False, alias="replayRecent"),
    heartbeat_sec: float = Query(default=15.0, ge=1.0, le=60.0, alias="heartbeatSec"),
) -> StreamingResponse:
    """Live Server-Sent Events (SSE) bus pushing real-time updates to Guest Portal & /inbox."""
    bus = get_bus()

    async def event_generator() -> AsyncIterator[str]:
        # Initial handshake comment + connected event
        yield _format_sse("connected", {"status": "connected", "timestamp": utc_now_iso()})

        if replay_recent:
            for ev in bus.recent_events[-20:]:
                yield _format_sse(
                    ev.get("type", "message"),
                    ev.get("payload", {}),
                    event_id=ev.get("id"),
                )

        sub = bus.subscribe()
        try:
            while True:
                if await request.is_disconnected():
                    break
                try:
                    event = await asyncio.wait_for(sub.__anext__(), timeout=heartbeat_sec)
                    yield _format_sse(
                        event.get("type", "message"),
                        event.get("payload", {}),
                        event_id=event.get("id"),
                    )
                except asyncio.TimeoutError:
                    yield f": heartbeat {utc_now_iso()}\n\n"
                except StopAsyncIteration:
                    break
        except asyncio.CancelledError:
            return
        finally:
            await sub.aclose()

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
