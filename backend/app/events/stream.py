"""Live updates for ``GET /stream`` (plan section 24.13).

One in-process bus. Each published item names its audience; the stream endpoint
filters by the caller's claims. A short ring buffer lets a client resume with
``Last-Event-ID``.
"""

import asyncio
import itertools
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from app.timeutil import format_utc as _format_at


@dataclass(frozen=True)
class Audience:
    admin: bool = True
    reservation_ids: tuple[str, ...] = ()
    vendor_ids: tuple[int, ...] = ()
    property_ids: tuple[str, ...] = ()
    worker_ids: tuple[int, ...] = ()


@dataclass
class Item:
    id: int
    type: str
    body: dict[str, Any]
    audience: Audience


@dataclass
class Bus:
    _buffer: deque = field(default_factory=lambda: deque(maxlen=2000))
    _ids: Any = field(default_factory=lambda: itertools.count(1))
    _waiters: set[asyncio.Queue] = field(default_factory=set)

    def publish(
        self,
        type_: str,
        ref_id: int | str | None,
        summary: str,
        at: datetime | None,
        audience: Audience | None = None,
        **extra: Any,
    ) -> Item:
        item = Item(
            id=next(self._ids),
            type=type_,
            body={
                "id": ref_id,
                "at": _format_at(at),
                "summary": summary,
                **extra,
            },
            audience=audience or Audience(),
        )
        self._buffer.append(item)
        for q in list(self._waiters):
            q.put_nowait(item)
        return item

    def since(self, last_id: int) -> list[Item]:
        return [i for i in self._buffer if i.id > last_id]

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue()
        self._waiters.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self._waiters.discard(q)

    def recent(self, type_prefix: str = "", limit: int = 50) -> list[Item]:
        return [i for i in self._buffer if i.type.startswith(type_prefix)][-limit:]


GUEST_TYPES = {"status.updated", "message.created", "consent.created"}
VENDOR_TYPES = {"ticket.offered", "ticket.updated", "ticket.ranked", "ticket.cancelled"}
PROPERTY_TYPES = {"issue.updated", "consent.created", "device.flagged", "report.created"}


def visible(item: Item, claims: Any) -> bool:
    a = item.audience
    role = claims.role
    if role in ("admin", "service"):
        return a.admin
    if role == "guest":
        return item.type in GUEST_TYPES and bool(
            set(a.reservation_ids) & set(claims.reservation_ids)
        )
    if role == "vendor":
        worker_id = getattr(claims, "worker_id", None)
        return (
            item.type in VENDOR_TYPES
            and claims.vendor_id in a.vendor_ids
            and (worker_id is None or not a.worker_ids or worker_id in a.worker_ids)
        )
    if role == "property_manager":
        return item.type in PROPERTY_TYPES and bool(set(a.property_ids) & set(claims.property_ids))
    return False
