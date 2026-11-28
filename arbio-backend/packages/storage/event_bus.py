from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator
from typing import Any

from packages.domain.models import utc_now_iso


class SSEEventBus:
    """In-process pub/sub event bus with ring buffer for SSE fan-out to Guest Portal & /inbox."""

    def __init__(self, max_recent: int = 200, max_queue_size: int = 256) -> None:
        self._max_recent = max_recent
        self._max_queue_size = max_queue_size
        self.recent_events: list[dict[str, Any]] = []
        self._subscribers: set[asyncio.Queue[dict[str, Any]]] = set()

    async def publish(self, event_type: str, payload: dict[str, Any]) -> None:
        event: dict[str, Any] = {
            "id": str(uuid.uuid4()),
            "type": event_type,
            "payload": payload,
            "timestamp": utc_now_iso(),
        }
        self.recent_events.append(event)
        if len(self.recent_events) > self._max_recent:
            del self.recent_events[: len(self.recent_events) - self._max_recent]

        stale: list[asyncio.Queue[dict[str, Any]]] = []
        for queue in list(self._subscribers):
            try:
                if queue.full():
                    try:
                        queue.get_nowait()
                    except asyncio.QueueEmpty:
                        pass
                queue.put_nowait(event)
            except Exception:
                stale.append(queue)
        for q in stale:
            self._subscribers.discard(q)

    async def subscribe(self) -> AsyncIterator[dict[str, Any]]:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=self._max_queue_size)
        self._subscribers.add(queue)
        try:
            while True:
                event = await queue.get()
                yield event
        finally:
            self._subscribers.discard(queue)

    @property
    def subscriber_count(self) -> int:
        return len(self._subscribers)

    def clear(self) -> None:
        self.recent_events.clear()


_event_bus: SSEEventBus | None = None


def get_event_bus() -> SSEEventBus:
    global _event_bus
    if _event_bus is None:
        _event_bus = SSEEventBus()
    return _event_bus


def reset_event_bus() -> None:
    global _event_bus
    _event_bus = SSEEventBus()
