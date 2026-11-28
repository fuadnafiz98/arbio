from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

from packages.domain.models import utc_now_iso

HorizonSource = Literal["tavily_radar", "clickhouse_sql", "pms_schedule", "weather_alert"]


@dataclass(frozen=True)
class HorizonSignal:
    """External or analytical disruption signal detected ahead of guest impact."""

    signal_id: str
    source: HorizonSource
    city: str
    title: str
    summary: str
    severity: Literal["urgent", "high", "medium", "low"] = "medium"
    affected_unit_ids: list[str] = field(default_factory=list)
    affected_reservation_ids: list[str] = field(default_factory=list)
    source_url: str | None = None
    valid_until: str | None = None
    detected_at: str = field(default_factory=utc_now_iso)


@dataclass(frozen=True)
class HorizonForecast:
    """Forecast bundle produced by the Milestone 2 Dynamic Horizon Engine."""

    generated_at: str
    window_hours: int
    signals: list[HorizonSignal] = field(default_factory=list)
    recommended_actions: list[dict[str, Any]] = field(default_factory=list)


class HorizonEnginePort(Protocol):
    """Milestone 2 port for Dynamic Horizon Engine (Tavily radar + ClickHouse + Gemini 4 Neon)."""

    async def scan_horizon(self, *, city: str | None = None, window_hours: int = 48) -> HorizonForecast: ...


class StubHorizonEngine:
    """No-op Milestone 2 stub returning an empty forecast until wired."""

    async def scan_horizon(self, *, city: str | None = None, window_hours: int = 48) -> HorizonForecast:
        return HorizonForecast(generated_at=utc_now_iso(), window_hours=window_hours)


__all__ = [
    "HorizonEnginePort",
    "HorizonForecast",
    "HorizonSignal",
    "HorizonSource",
    "StubHorizonEngine",
]
