from datetime import UTC, datetime


def as_utc(value: datetime) -> datetime:
    if value.utcoffset() is None:
        raise ValueError("Time must include a UTC offset")
    return value.astimezone(UTC)


class RealClock:
    def now(self) -> datetime:
        return datetime.now(UTC)


class SimulatedClock:
    def __init__(self, snapshot_at: datetime):
        self._now = as_utc(snapshot_at)

    def now(self) -> datetime:
        return self._now

    def advance(self, to: datetime) -> None:
        target = as_utc(to)
        if target < self._now:
            raise ValueError("The simulated clock cannot move backwards")
        self._now = target


class Clock:
    """The service clock. Nothing else in the engine calls ``datetime.now()``.

    In simulated mode time only moves through ``set``; ``/sim/advance`` persists it in
    ``sim_state`` so a restart resumes at the same moment.
    """

    def __init__(self, simulated: bool, start: datetime | None = None):
        self.simulated = simulated
        self._sim = SimulatedClock(start or datetime.now(UTC)) if simulated else None
        self._real = RealClock()

    @property
    def mode(self) -> str:
        return "simulated" if self.simulated else "real"

    def now(self) -> datetime:
        return self._sim.now() if self._sim else self._real.now()

    def set(self, to: datetime) -> None:
        if not self._sim:
            raise ValueError("The real clock cannot be moved")
        self._sim.advance(to)

    def reset(self, to: datetime) -> None:
        """Jump to a time, also backwards. Only for /sim/load and /sim/reset."""
        if not self._sim:
            raise ValueError("The real clock cannot be moved")
        self._sim = SimulatedClock(to)
