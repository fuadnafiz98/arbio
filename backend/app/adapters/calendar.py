"""The automatic check-in guide, sent two days before arrival at 10:00.

The guide is built from the unit, its building and property, with credential handles
in place of codes. Scheduled guides are rows in ``messages`` with ``scheduled_for``,
so the engine can hold and replace them (section 25.6).
"""

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from app.ingest.redact import make_handle

BERLIN = ZoneInfo("Europe/Berlin")


def guide_send_at(arrival: date) -> datetime:
    return datetime.combine(arrival - timedelta(days=2), time(10, 0), BERLIN)


def checkin_guide(
    *,
    first_name: str,
    unit: dict,
    reservation: dict,
    address: str | None,
    has_door_code: bool,
    building_code_scope: str | None,
    key_box: bool,
    wifi: bool,
) -> str:
    prof = unit.get("profile") or {}
    lines = [
        f"Hi {first_name}, your stay at {prof.get('name') or unit.get('name')} starts on "
        f"{reservation['arrival_date']}. "
        f"Check-in from {reservation.get('check_in_time') or '15:00'}, "
        f"check-out until {reservation.get('check_out_time') or '11:00'}."
    ]
    if address:
        loc = prof.get("locationInBuilding")
        lines.append(f"Address: {address}." + (f" {loc}." if loc else ""))
    if has_door_code:
        lines.append(
            "Your personal code for all doors: "
            + make_handle(reservation["resource_id"], "door_code")
        )
    if building_code_scope:
        lines.append("Building door code: " + make_handle(building_code_scope, "building_code"))
    if key_box:
        lines.append(
            f"Key box in the bike room, box {prof.get('unitNumber')}, code "
            + make_handle(unit["resourceId"], "key_box")
        )
    if wifi:
        ssid = (prof.get("wifiDetails") or {}).get("ssid")
        lines.append(f"Wifi: {ssid} / " + make_handle(unit["resourceId"], "wifi"))
    lines.append("If you need anything, just reply to this message.")
    return "\n".join(lines)
