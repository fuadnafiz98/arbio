from __future__ import annotations

import threading
from datetime import UTC, datetime, timedelta
from typing import Any


def _parse_utc_datetime(dt_or_iso: datetime | str) -> datetime:
    """Parse a datetime or ISO-8601 string into a timezone-aware UTC datetime."""
    if isinstance(dt_or_iso, datetime):
        dt = dt_or_iso
    elif isinstance(dt_or_iso, str):
        raw = dt_or_iso.strip()
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        dt = datetime.fromisoformat(raw)
    else:
        raise TypeError(f"Expected datetime or ISO string, got {type(dt_or_iso).__name__}")

    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


class Clock:
    """Thread- and async-safe UTC clock supporting real wall-clock, frozen, and offset time."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._frozen_at: datetime | None = None
        self._offset: timedelta = timedelta(0)

    def now(self) -> datetime:
        """Return the current UTC datetime (real, offset, or frozen)."""
        with self._lock:
            if self._frozen_at is not None:
                return self._frozen_at
            return datetime.now(UTC) + self._offset

    def now_iso(self) -> str:
        """Return the current UTC timestamp as an ISO-8601 string."""
        return self.now().isoformat()

    def freeze(self, dt_or_iso: datetime | str) -> datetime:
        """Freeze the clock at a specific UTC datetime or ISO-8601 timestamp."""
        parsed = _parse_utc_datetime(dt_or_iso)
        with self._lock:
            self._frozen_at = parsed
            self._offset = timedelta(0)
            return self._frozen_at

    def advance(
        self,
        *,
        seconds: float = 0.0,
        minutes: float = 0.0,
        hours: float = 0.0,
        days: float = 0.0,
    ) -> datetime:
        """Advance the clock by the given duration.

        If frozen, moves the frozen timestamp forward. Otherwise adjusts the
        simulated offset applied to real wall-clock UTC time.
        """
        delta = timedelta(seconds=seconds, minutes=minutes, hours=hours, days=days)
        with self._lock:
            if self._frozen_at is not None:
                self._frozen_at = self._frozen_at + delta
                return self._frozen_at
            self._offset = self._offset + delta
            return datetime.now(UTC) + self._offset

    def reset(self) -> datetime:
        """Unfreeze the clock and clear any simulated time offset."""
        with self._lock:
            self._frozen_at = None
            self._offset = timedelta(0)
            return datetime.now(UTC)

    def status(self) -> dict[str, Any]:
        """Return diagnostic clock state for status endpoints and replay traces."""
        with self._lock:
            if self._frozen_at is not None:
                mode = "frozen"
                current = self._frozen_at
            elif self._offset != timedelta(0):
                mode = "offset"
                current = datetime.now(UTC) + self._offset
            else:
                mode = "realtime"
                current = datetime.now(UTC)
            return {
                "mode": mode,
                "now": current.isoformat(),
                "frozen": self._frozen_at is not None,
                "frozenAt": self._frozen_at.isoformat() if self._frozen_at is not None else None,
                "offsetSeconds": self._offset.total_seconds(),
            }


clock = Clock()


def now() -> datetime:
    return clock.now()


def now_iso() -> str:
    return clock.now_iso()


def freeze(dt_or_iso: datetime | str) -> datetime:
    return clock.freeze(dt_or_iso)


def advance(
    *,
    seconds: float = 0.0,
    minutes: float = 0.0,
    hours: float = 0.0,
    days: float = 0.0,
) -> datetime:
    return clock.advance(seconds=seconds, minutes=minutes, hours=hours, days=days)


def reset() -> datetime:
    return clock.reset()


def status() -> dict[str, Any]:
    return clock.status()
