"""``stay_lifecycle``: single rolling watcher for all declarative before-arrival & after-departure triggers.

Runs every 15 minutes over active and recently-departed stays, delegates stay boundary
calculation and occupancy guarding to ``app.stays.lifecycle.evaluate_stay``, and emits
deduplicated findings only when a subscribed playbook's pre-check reports actionable issues.
"""

from datetime import timedelta
from typing import Any

import sqlalchemy as sa

from app.db.models import reservations
from app.playbooks import store as playbook_store
from app.scheduler.handlers.base import LIVE, local_date, result, unit_rows
from app.stays.lifecycle import POST_DEPARTURE_WINDOW_HOURS, evaluate_stay

SCAN_STATES = (*LIVE, "completed")
LOOKAHEAD_DAYS = 3
LOOKBACK_DAYS = 1


async def run(services: Any, task: Any) -> dict[str, Any]:
    now = services.now()
    today = local_date(now)
    events = found = deferred = overstays = 0
    async with services.db.tx() as tx:
        pbs = [pb for pb in await playbook_store.bodies(tx) if pb.triggers]
        if not pbs:
            return result()
        units_map = await unit_rows(tx)
        stays = await tx.all(
            tx.select(
                reservations,
                reservations.c.lifecycle_state.in_(SCAN_STATES),
                sa.or_(
                    sa.and_(
                        reservations.c.arrival_date >= today - timedelta(days=1),
                        reservations.c.arrival_date <= today + timedelta(days=LOOKAHEAD_DAYS),
                    ),
                    sa.and_(
                        reservations.c.departure_date >= today - timedelta(days=LOOKBACK_DAYS),
                        reservations.c.departure_date <= today + timedelta(days=1),
                    ),
                    reservations.c.actual_checkout_at
                    >= now - timedelta(hours=POST_DEPARTURE_WINDOW_HOURS),
                ),
            ).order_by(reservations.c.arrival_date, reservations.c.resource_id)
        )
        for stay in stays:
            out = await evaluate_stay(
                tx,
                services,
                stay,
                task=task,
                playbooks_list=pbs,
                units_by_id=units_map,
            )
            events += out["events"]
            found += out["findings"]
            deferred += out["deferred"]
            overstays += out["overstays"]
    return result(events, found, deferred=deferred, overstays=overstays)
