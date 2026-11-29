"""The protected checks, seeded at load. A model can bring them earlier, never silence them."""

from datetime import datetime, timedelta

from app.db.models import scheduled_tasks
from app.db.session import Tx

SEED = [
    ("booking_overlap", "booking_overlap", "cron", "0 7 * * *"),
    ("lock_health", "lock_health", "cron", "0 12 * * *"),
    ("unanswered", "unanswered", "interval", "5m"),
    ("mailbox", "mailbox", "interval", "15m"),
    ("commitments", "commitments", "interval", "1h"),
    ("promises_due", "promises_due", "interval", "5m"),
    ("queue_wait", "queue_wait", "interval", "1m"),
    ("vendor_coverage", "vendor_coverage", "cron", "0 8 * * *"),
    ("fault_impacts", "fault_impacts", "interval", "30m"),
    ("operating_lesson_review", "operating_lesson_review", "cron", "0 2 * * *"),
    ("operations_plan", "operations_plan", "interval", "1h"),
    ("weather_watch", "weather_watch", "interval", "3h"),
    ("stay_lifecycle", "stay_lifecycle", "interval", "15m"),
]


async def seed_tasks(tx: Tx, now: datetime) -> int:
    from app.scheduler.loop import next_run

    rows = []
    for name, handler, kind, value in SEED:
        rows.append(
            {
                "name": name,
                "handler": handler,
                "params": {},
                "schedule_kind": kind,
                "schedule_value": value,
                # The startup sweep runs every check once; the base schedule follows.
                "next_run_at": next_run(kind, value, now + timedelta(seconds=1)),
                "created_by": "seed",
                "protected": True,
            }
        )
    return await tx.insert_many(scheduled_tasks, rows)
