"""UTC inside, local time at the edges (plan section 5).

Every stored and computed instant is UTC. Three kinds of value stay local because they
are not instants: dates (arrival, departure, hold nights), wall-clock times (check-in,
vendor hours, staff shifts), and schedules written as a time of day. This is the only
module that names a timezone.
"""

from datetime import UTC, date, datetime, time
from typing import Any
from zoneinfo import ZoneInfo

DEFAULT_TZ = "Europe/Berlin"

CITY_TIMEZONES: dict[str, str] = {
    "berlin": "Europe/Berlin",
    "vienna": "Europe/Vienna",
    "wien": "Europe/Vienna",
}

DEFAULT_ZONE = ZoneInfo(DEFAULT_TZ)


def tz_name_for_city(city: str | None) -> str:
    if not city:
        return DEFAULT_TZ
    return CITY_TIMEZONES.get(city.strip().lower(), DEFAULT_TZ)


def zone(tz_name: str | None = None) -> ZoneInfo:
    if not tz_name:
        return DEFAULT_ZONE
    try:
        return ZoneInfo(tz_name)
    except Exception:
        return DEFAULT_ZONE


def to_utc(dt: datetime, tz_name: str | None = None) -> datetime:
    """Convert any datetime to UTC; naive datetimes are read in ``tz_name``."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=zone(tz_name)).astimezone(UTC)
    return dt.astimezone(UTC)


def to_local(dt: datetime, tz_name: str | None = None) -> datetime:
    """Convert an instant to the property's local time."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(zone(tz_name))


def local_date(dt: datetime, tz_name: str | None = None) -> date:
    return to_local(dt, tz_name).date()


def combine_local(day: date, clock: time, tz_name: str | None = None) -> datetime:
    """Combine a local date and wall-clock time, returning a UTC instant."""
    return datetime.combine(day, clock, zone(tz_name)).astimezone(UTC)


def format_utc(dt: datetime | None) -> str | None:
    """ISO 8601 in UTC ending in ``Z`` (plan section 24.1)."""
    if dt is None:
        return None
    u = dt.astimezone(UTC) if dt.tzinfo is not None else dt.replace(tzinfo=UTC)
    return u.isoformat().replace("+00:00", "Z")


async def tz_for_property(tx: Any, property_id: str | None) -> str:
    if not property_id:
        return DEFAULT_TZ
    from app.db.models import properties

    prop = await tx.get(properties, property_id)
    if prop is None:
        return DEFAULT_TZ
    if "timezone" in prop and prop["timezone"]:
        return str(prop["timezone"])
    return tz_name_for_city(prop["city"])


async def tz_for_unit(tx: Any, unit_id: str | None) -> str:
    if not unit_id:
        return DEFAULT_TZ
    from app.db.models import units

    unit = await tx.get(units, unit_id)
    if unit is None:
        return DEFAULT_TZ
    if unit["property_id"]:
        return await tz_for_property(tx, unit["property_id"])
    return tz_name_for_city(unit["city"])


__all__ = [
    "CITY_TIMEZONES",
    "DEFAULT_TZ",
    "DEFAULT_ZONE",
    "UTC",
    "combine_local",
    "format_utc",
    "local_date",
    "to_local",
    "to_utc",
    "tz_for_property",
    "tz_for_unit",
    "tz_name_for_city",
    "zone",
]
