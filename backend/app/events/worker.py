"""The worker: one event at a time, each handed to the sessions it concerns (section 7).

Events are taken with ``SELECT ... FOR UPDATE SKIP LOCKED``. Guest messages from one
sender within 60 seconds are handled in one turn and get one reply.
"""

import asyncio
import logging
import traceback
from typing import Any

from app.db.models import agent_sessions, events
from app.events.dispatcher import dispatch_pending
from app.events.queue import claim_burst, claim_next
from app.events.stream import Audience

log = logging.getLogger(__name__)


async def process_one(services: Any) -> bool:
    from app.agent.session import SessionBusy
    from app.agent.turn import run_turn
    from app.routing.pipeline import route

    async with services.db.tx() as tx:
        ev = await claim_next(tx, services.now())
        if ev is None:
            return False
        burst = await claim_burst(tx, ev)
    batch = [ev] + [b for b in burst if b["id"] != ev["id"]]
    status, error = "done", None
    session_ids = []
    try:
        routed = await route(services, batch)
        session_ids = [target.session_id for target in routed.targets]
        for target in routed.targets:
            try:
                await run_turn(
                    services, target.session_id, batch, mode=target.mode, note=target.note
                )
            except SessionBusy:
                status = "queued"  # another worker holds the session; try again later
        if not routed.targets and routed.unlinked:
            status = "unlinked"
    except Exception as exc:  # one bad event must not stop the queue
        log.exception("Event %s failed", ev["id"])
        status, error = "failed", f"{type(exc).__name__}: {exc}\n{traceback.format_exc()[-1500:]}"
    async with services.db.tx() as tx:
        for row in batch:
            await tx.set(events, row["id"], status=status, error=error, processed_at=services.now())
        case_ids = (
            await tx.scalars(
                tx.select_cols(agent_sessions, agent_sessions.c.subject_id).where(
                    agent_sessions.c.id.in_(session_ids),
                    agent_sessions.c.subject_type == "case",
                )
            )
            if session_ids and status != "queued"
            else []
        )
    if status != "queued":
        services.bus.publish(
            "turn.completed",
            ev["id"],
            "Turn completed",
            services.now(),
            Audience(),
            event_ids=[row["id"] for row in batch],
            case_ids=case_ids,
            message_ids=[
                row["refs"]["message_id"] for row in batch if row["refs"].get("message_id")
            ],
            reservation_id=ev["refs"].get("reservationResourceId")
            or ev["refs"].get("reservation_id"),
            status=status,
        )
    return True


async def drain(services: Any, max_events: int = 2000) -> int:
    """Process every due event, then deliver queued messages. Returns events processed."""
    n = 0
    while n < max_events and await process_one(services):
        n += 1
    await dispatch_pending(services)
    return n


async def run_forever(services: Any, interval: float = 1.0) -> None:
    from app.scheduler.loop import tick

    while True:
        try:
            services.wake.clear()
            if not services.clock.simulated:
                await tick(services)
            await drain(services)
            await services.analytics.flush()
        except asyncio.CancelledError:
            raise
        except Exception:  # keep the loop alive; the error is logged
            log.exception("Background loop failed")
        try:
            await asyncio.wait_for(services.wake.wait(), timeout=interval)
        except TimeoutError:
            pass
