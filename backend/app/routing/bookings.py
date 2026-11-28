"""A new booking from the channel manager (mock): stored as a reservation row."""

import re
from datetime import date
from typing import Any

from app.db.models import reservations, units
from app.db.session import Row, Tx

MONTHS = {
    m: i
    for i, m in enumerate(
        [
            "january",
            "february",
            "march",
            "april",
            "may",
            "june",
            "july",
            "august",
            "september",
            "october",
            "november",
            "december",
        ],
        start=1,
    )
}


async def record_new_booking(tx: Tx, services: Any, ev: Row) -> str | None:
    refs = ev["refs"] or {}
    unit_id = refs.get("unitResourceId") or refs.get("unit_id")
    if not unit_id or not await tx.get(units, unit_id):
        return None
    text = ev["text"] or ""
    m = re.search(r"from (\d{1,2})\s*(\w+)? to (\d{1,2}) (\w+)", text, re.I)
    if not m:
        return None
    year = services.now().year
    month_to = MONTHS.get(m.group(4).lower(), services.now().month)
    month_from = MONTHS.get(
        (m.group(2) or "").lower(), month_to if int(m.group(1)) <= int(m.group(3)) else month_to - 1
    )
    arrival = date(year, month_from, int(m.group(1)))
    departure = date(year, month_to, int(m.group(3)))
    guests = re.search(r"(\d+) guests?", text)
    rid = f"rsv-new{ev['id']:07d}"[:16]
    channel = "airbnbOfficial" if "airbnb" in text.lower() else "direct"
    await tx.insert(
        reservations,
        {
            "resource_id": rid,
            "unit_id": unit_id,
            "lifecycle_state": "confirmed",
            "payment_state": "pending",
            "channel": channel,
            "arrival_date": arrival,
            "departure_date": departure,
            "check_in_time": "15:00",
            "check_out_time": "10:00",
            "guest_first_name": "New",
            "guest_name": "New guest",
            "language": "en",
            "num_guests": int(guests.group(1)) if guests else None,
            "created_at": ev["at"],
            "raw": {"source": "replay", "event_id": ev["id"]},
        },
    )
    return rid
