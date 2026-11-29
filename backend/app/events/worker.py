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


async def process_one(services: Any, *, queue: str | None = None) -> bool:
    async with services.db.activity():
        batch = []
        try:
            async with services.db.tx() as tx:
                ev = await claim_next(tx, services.now(), queue=queue)
                if ev is None:
                    return False
                burst = await claim_burst(tx, ev)
                batch = [ev, *burst]
            await _run_batch(services, batch)
        except asyncio.CancelledError:
            if batch:
                async with services.db.tx() as tx:
                    await tx.execute(
                        tx.update(
                            events,
                            events.c.id.in_([row["id"] for row in batch]),
                            events.c.status == "processing",
                        ).values(status="queued", error=None, processed_at=None)
                    )
                services.wake.set()
            raise
    return True


async def _run_batch(services: Any, batch: list[Any]) -> None:
    from app.agent.session import SessionBusy
    from app.agent.turn import run_turn
    from app.routing.pipeline import route

    ev = batch[0]
    status, error = "done", None
    session_ids = []
    failures: list[str] = []
    try:
        if ev["kind"] == "planning_replan":
            from app.planning.service import run as run_plan

            await run_plan(
                services,
                unit_ids=ev["refs"].get("unit_ids") or [],
                trigger=ev["refs"].get("trigger") or "operational_change",
                request_key=f"event:{ev['id']}",
            )
        else:
            routed = await route(services, batch)
            session_ids = [target.session_id for target in routed.targets]
            for target in routed.targets:
                try:
                    await run_turn(
                        services,
                        target.session_id,
                        batch,
                        mode=target.mode,
                        note=target.note,
                        observations=target.observations,
                        confidence=target.confidence,
                        need_ids=target.need_ids,
                    )
                except SessionBusy:
                    status = "queued"  # another worker holds the session; try again later
                except Exception as exc:
                    # One session's failure must not cost the other sessions their turn.
                    log.exception("Event %s failed for session %s", ev["id"], target.session_id)
                    failures.append(
                        f"session {target.session_id}: {type(exc).__name__}: {exc}\n"
                        f"{traceback.format_exc()[-1500:]}"
                    )
            if failures and status != "queued":
                status, error = "failed", "\n".join(failures)
            if not routed.targets and routed.unlinked:
                status = "unlinked"
    except Exception as exc:  # one bad event must not stop the queue
        log.exception("Event %s failed", ev["id"])
        status, error = "failed", f"{type(exc).__name__}: {exc}\n{traceback.format_exc()[-1500:]}"
    async with services.db.tx() as tx:
        for row in batch:
            await tx.set(
                events,
                row["id"],
                status=status,
                error=error,
                processed_at=None if status == "queued" else services.now(),
            )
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


async def drain(services: Any, max_events: int = 2000, *, queue: str | None = None) -> int:
    """Process due events (live queue before background unless ``queue`` is specified), then dispatch."""
    n = 0
    if queue is not None:
        while n < max_events and await process_one(services, queue=queue):
            n += 1
    else:
        # Live events are always drained before background findings (section 7),
        # while keeping strict FIFO (at, id) within each queue.
        while n < max_events:
            if await process_one(services, queue="live"):
                n += 1
            elif await process_one(services, queue="background"):
                n += 1
            else:
                break
    async with services.db.activity():
        await dispatch_pending(services)
    return n


async def _queue_worker(services: Any, queue: str, interval: float) -> None:
    while True:
        try:
            if not await process_one(services, queue=queue):
                if services.wake.is_set():
                    await asyncio.sleep(min(interval, 0.1))
                else:
                    try:
                        await asyncio.wait_for(services.wake.wait(), timeout=interval)
                    except TimeoutError:
                        pass
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Queue worker (%s) failed", queue)
            await asyncio.sleep(interval)


async def run_forever(services: Any, interval: float = 1.0) -> None:
    from app.scheduler.loop import tick

    live_n = getattr(services.settings, "workers_live", 3)
    bg_n = getattr(services.settings, "workers_background", 1)
    workers = [
        asyncio.create_task(_queue_worker(services, "live", interval)) for _ in range(live_n)
    ] + [asyncio.create_task(_queue_worker(services, "background", interval)) for _ in range(bg_n)]
    try:
        while True:
            try:
                services.wake.clear()
                async with services.db.activity():
                    if not services.clock.simulated:
                        await tick(services)
                    await dispatch_pending(services)
                await services.analytics.flush()
            except asyncio.CancelledError:
                raise
            except Exception:  # keep the loop alive; the error is logged
                log.exception("Background loop failed")
            try:
                await asyncio.wait_for(services.wake.wait(), timeout=interval)
            except TimeoutError:
                pass
    finally:
        for w in workers:
            w.cancel()
        await asyncio.gather(*workers, return_exceptions=True)
