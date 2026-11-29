"""The simulated clock driving a replay (plan sections 24.15 and 28).

``advance`` steps through every moment that matters between now and the target: pack
events, scheduled task runs and queued engine events. At each moment it sets the
clock, releases due pack events (checking conditions and the world), runs due tasks,
lets the world react, and drains the queue, so replies carry the right timestamps.
"""

from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any

import sqlalchemy as sa

from app.db.models import events, scheduled_tasks, sim_state
from app.events.envelope import Attachment, EventIn
from app.events.queue import enqueue
from app.events.stream import Audience
from app.events.worker import drain
from app.replay import conditions, world
from app.replay.situations import ScheduledEvent, Timeline, read_timeline
from app.scheduler.loop import tick
from app.timeutil import DEFAULT_ZONE as BERLIN

MAX_STEPS = 5000


def _local(value: datetime) -> str:
    """Times shown to the clock bar are Europe/Berlin, with their offset."""
    return value.astimezone(BERLIN).isoformat()


@lru_cache(maxsize=4)
def _timeline(path: str) -> Timeline:
    return read_timeline(Path(path))


async def timeline(services: Any) -> Timeline:
    async with services.db.tx() as tx:
        row = await tx.get(sim_state, tx.org)
    path = row["pack_path"] if row and row["pack_path"] else str(services.settings.pack_path)
    return _timeline(path)


async def load(
    services: Any, *, pack_path: str | None = None, branch: dict | None = None, sweep: bool = True
) -> dict[str, Any]:
    from app.replay.pack_loader import load_pack

    async with services.db.activity(exclusive=True):
        out = await load_pack(services, Path(pack_path) if pack_path else None, branch=branch)
        if sweep:
            out["startup_sweep"] = await startup_sweep(services)
        services.bus.publish("clock.advanced", None, "pack loaded", services.now(), Audience())
        return out


async def startup_sweep(services: Any) -> dict[str, Any]:
    """Every check runs once over the whole pack (section 21)."""
    try:
        from app.scheduler.handlers import startup_sweep as sweep
    except ImportError:
        sweep = None
    if sweep is not None:
        ran = await sweep(services)
    else:
        async with services.db.tx() as tx:
            await tx.execute(
                tx.update(scheduled_tasks, scheduled_tasks.c.protected.is_(True)).values(
                    override_next_run_at=services.now(), override_reason="startup sweep"
                )
            )
        ran = await tick(services)
    processed = await drain(services)
    async with services.db.tx() as tx:
        moves = await world.react(tx, services)
    processed += await drain(services)
    return {
        "tasks": ran if isinstance(ran, list) else ran,
        "events_processed": processed,
        "world_moves": moves,
    }


async def _release(services: Any, ev: ScheduledEvent) -> str:
    async with services.db.tx() as tx:
        if await tx.first(tx.select(events, events.c.dedupe_key == ev.dedupe_key)):
            return "duplicate"
        reason = await world.withhold(tx, services, ev)
        if reason:
            row = await tx.get(sim_state, tx.org)
            withheld = list(row["withheld"] or []) + [{"key": ev.dedupe_key, "reason": reason}]
            await tx.execute(
                tx.update(sim_state, sim_state.c.organisation_id == tx.org).values(
                    withheld=withheld
                )
            )
            repl = world.replacement(ev)
            if repl is not None:
                await enqueue(tx, services, repl)
                return "replaced"
            return "withheld"
        if ev.conditional and not await conditions.holds(tx, services, ev.dedupe_key):
            row = await tx.get(sim_state, tx.org)
            withheld = list(row["withheld"] or []) + [
                {"key": ev.dedupe_key, "reason": "condition not met"}
            ]
            await tx.execute(
                tx.update(sim_state, sim_state.c.organisation_id == tx.org).values(
                    withheld=withheld
                )
            )
            return "withheld"
        refs = dict(ev.refs)
        attachments = (
            [
                Attachment(url=f"pack:{a}", mime="image/jpeg", description=a)
                for a in refs.pop("attachments", []) or []
            ]
            if isinstance(refs.get("attachments"), list)
            else []
        )
        text = ev.text
        if ev.conditional:
            # "If ...: <what happens>" — the condition held; keep what happens.
            text = text.split(":", 1)[1].strip() if ":" in text else text
        await enqueue(
            tx,
            services,
            EventIn(
                at=ev.at,
                kind=ev.kind,
                source="replay",
                by=ev.by,
                sender_type="guest" if ev.by == "guest" else None,
                refs=refs,
                text=text,
                attachments=attachments,
                dedupe_key=ev.dedupe_key,
            ),
        )
    return "released"


async def _next_moment(
    services: Any, tl: Timeline, after: datetime, until: datetime
) -> datetime | None:
    candidates = [e.at for e in tl.events if after < e.at <= until]
    async with services.db.tx() as tx:
        task_at = await tx.scalar(
            sa.select(
                sa.func.min(
                    sa.func.coalesce(
                        scheduled_tasks.c.override_next_run_at, scheduled_tasks.c.next_run_at
                    )
                )
            ).where(
                scheduled_tasks.c.organisation_id == tx.org,
                scheduled_tasks.c.enabled.is_(True),
                sa.func.coalesce(
                    scheduled_tasks.c.override_next_run_at, scheduled_tasks.c.next_run_at
                )
                > after,
                sa.func.coalesce(
                    scheduled_tasks.c.override_next_run_at, scheduled_tasks.c.next_run_at
                )
                <= until,
            )
        )
        ev_at = await tx.scalar(
            sa.select(sa.func.min(events.c.at)).where(
                events.c.organisation_id == tx.org,
                events.c.status == "queued",
                events.c.at > after,
                events.c.at <= until,
            )
        )
    candidates += [t for t in (task_at, ev_at) if t]
    # The world's vendors move a few minutes after an offer and after the work.
    candidates.append(min(after + timedelta(minutes=15), until))
    return min(candidates) if candidates else None


async def advance(
    services: Any,
    *,
    to: datetime | None = None,
    by_minutes: int | None = None,
    to_next_event: bool = False,
    background: bool = True,
) -> dict[str, Any]:
    """Move the simulated clock and process what falls due.

    ``background=False`` drains only the live queue; background findings (sweeps) are
    left to the background workers, so a guest flow is not held up by them.
    """
    async with services.db.activity():
        return await _advance(
            services,
            to=to,
            by_minutes=by_minutes,
            to_next_event=to_next_event,
            background=background,
        )


async def _advance(
    services: Any,
    *,
    to: datetime | None,
    by_minutes: int | None,
    to_next_event: bool,
    background: bool = True,
) -> dict[str, Any]:
    if not services.clock.simulated:
        raise ValueError("The clock is real; SIM_MODE is off")
    tl = await timeline(services)
    start = services.now()
    if to_next_event:
        nxt = next((e.at for e in tl.events if e.at > start), None)
        target = nxt or start
    elif by_minutes is not None:
        target = start + timedelta(minutes=by_minutes)
    elif to is not None:
        target = to
    else:
        raise ValueError("Give to, by_minutes or to_next_event")
    if target < start:
        raise ValueError("The simulated clock cannot move backwards")
    queue = None if background else "live"
    released = processed = tasks = 0
    current = start
    for _ in range(MAX_STEPS):
        # Work due now first (decisions made between advances, queued events).
        processed += await drain(services, queue=queue)
        moment = await _next_moment(services, tl, current, target)
        if moment is None:
            break
        services.clock.set(moment)
        current = moment
        for ev in [e for e in tl.events if e.at == moment]:
            if await _release(services, ev) in ("released", "replaced"):
                released += 1
        tasks += len(await tick(services))
        async with services.db.tx() as tx:
            await world.react(tx, services)
        processed += await drain(services, queue=queue)
        if current >= target:
            break
    if services.now() < target:
        services.clock.set(target)
    processed += await drain(services, queue=queue)
    async with services.db.tx() as tx:
        await tx.execute(
            tx.update(sim_state, sim_state.c.organisation_id == tx.org).values(now=services.now())
        )
    await services.analytics.flush()
    services.bus.publish("clock.advanced", None, _local(services.now()), services.now(), Audience())
    return {
        "now": _local(services.now()),
        "events_released": released,
        "tasks_run": tasks,
        "events_processed": processed,
    }


async def reset(services: Any) -> dict[str, Any]:
    """Clear engine tables, keep the pack, and reload it at the snapshot."""
    async with services.db.activity(exclusive=True):
        async with services.db.tx() as tx:
            row = await tx.get(sim_state, tx.org)
        out = await load(
            services,
            pack_path=row["pack_path"] if row else None,
            branch=row["branch"] if row else None,
        )
        await services.analytics.truncate()
        return out


async def state(services: Any) -> dict[str, Any]:
    tl = await timeline(services)
    now = services.now()
    async with services.db.tx() as tx:
        depth = await tx.count(events, events.c.status == "queued", events.c.at <= now)
        row = await tx.get(sim_state, tx.org)
    upcoming = [
        {
            "at": e.at.isoformat(),
            "key": e.dedupe_key,
            "kind": e.kind,
            "conditional": e.conditional,
            "situation": e.situation_id,
        }
        for e in tl.events
        if e.at > now
    ][:10]
    return {
        "now": _local(now),
        "mode": services.clock.mode,
        "queue_depth": depth,
        "next_events": upcoming,
        "snapshot_at": row["snapshot_at"].isoformat() if row else None,
        "branch": row["branch"] if row else {},
        "withheld": row["withheld"] if row else [],
    }
