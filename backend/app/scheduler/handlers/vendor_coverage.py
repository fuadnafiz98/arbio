"""``vendor_coverage``: every trade and city with no active vendor, or only an emergency
rate, in the next 72 hours (plan section 18). Reported to Property Management of the
city as one hand-over ticket per city and day; no session is woken."""

from datetime import timedelta
from typing import Any

from app.scheduler.handlers.base import BERLIN, add_finding, local_date, result
from app.tickets import service as tickets

HORIZON = timedelta(hours=72)
GAPS = ("none", "emergency_only")
PM_TEAMS = {
    "berlin": "property_management_de",
    "wien": "property_management_at",
    "vienna": "property_management_at",
}


def pm_team(city: str | None) -> str:
    return PM_TEAMS.get((city or "").strip().lower(), "central_ops")


def _line(row: dict[str, Any]) -> str:
    what = "no vendor" if row["status"] == "none" else "only at the emergency rate"
    detail = f": {row['detail']}" if row.get("detail") else ""
    return f"{row['trade']} in {row['city']}, {what}{detail}"


async def run(services: Any, task: Any) -> dict[str, Any]:
    from app.vendors.coverage import coverage  # written alongside; imported when it runs

    now = services.now()
    day = local_date(now).isoformat()
    found = 0
    tickets_created = 0
    async with services.db.tx() as tx:
        rows = [r for r in await coverage(tx, services, now, now + HORIZON) if r["status"] in GAPS]
        by_city: dict[str, list[dict[str, Any]]] = {}
        for row in rows:
            by_city.setdefault(row["city"], []).append(row)
            finding = await add_finding(
                tx,
                services,
                task,
                check="vendor_coverage",
                dedupe_key=f"vendor_coverage:{row['city']}:{row['trade']}:{row['status']}:{day}",
                summary=f"Coverage gap, next 72 hours: {_line(row)}",
                subject_ref=f"trade:{row['trade']}",
                proof=[f"vendor:{v}" for v in row.get("vendor_ids") or []],
                city=row["city"],
                severity=60 if row["status"] == "none" else 40,
            )
            found += finding is not None
        for city, gaps in sorted(by_city.items()):
            body = (
                f"Vendor coverage in {city} for the next 72 hours "
                f"(from {now.astimezone(BERLIN):%a %d %b %H:%M}) has {len(gaps)} gap"
                f"{'s' if len(gaps) != 1 else ''}:\n" + "\n".join(f"- {_line(g)}" for g in gaps)
            )
            _, created = await tickets.create(
                tx,
                services,
                type="handover",
                owner_type="team",
                owner_ref=pm_team(city),
                title="Vendor coverage gaps, next 72 hours",
                brief={
                    "body": body,
                    "gaps": [
                        {
                            "trade": g["trade"],
                            "city": g["city"],
                            "status": g["status"],
                            "vendor_ids": list(g.get("vendor_ids") or []),
                            "detail": g.get("detail"),
                        }
                        for g in gaps
                    ],
                },
                goal_key=f"coverage:{city}:{day}",
            )
            tickets_created += created
    return result(0, found, tickets=tickets_created)
