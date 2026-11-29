"""Put the horizon and old-work check on the background queue."""

from typing import Any

from app.planning.service import request_replan
from app.scheduler.loop import effective


async def run(services: Any, task: Any) -> dict[str, int]:
    planned = effective(task) or services.now()
    async with services.db.tx() as tx:
        emitted = await request_replan(
            tx,
            services,
            [],
            "calendar_sweep",
            key=f"sweep:{task['id']}:{planned.isoformat()}",
        )
    return {"events": int(emitted), "findings": 0}
