"""Daily weather forecasts for the cities we operate in, and what they mean for a stay.

``WEATHER_MODE`` picks the source:

- ``fixture`` (default): ``config/weather.fixture.json``. The demo clock is simulated, so a
  fixed forecast keeps a replay the same every time.
- ``live``: Open-Meteo's free forecast API (no key). Only the city's coordinates are sent.
- ``off``: no forecast; the weather check finds nothing.

A forecast is a list of days, each ``{date, min_c, max_c, precip_mm, snow_cm, gust_kmh,
summary}``. ``assess`` turns the days of a stay's first nights into signals the agent
can act on (``cold``, ``frost``, ``ice``, ``snow``, ``heat``, ``storm``, ``heavy_rain``).
"""

import json
import logging
from datetime import date, timedelta
from typing import Any

import httpx

log = logging.getLogger(__name__)

OPEN_METEO = "https://api.open-meteo.com/v1/forecast"
COORDS = {"Berlin": (52.52, 13.405), "Wien": (48.2082, 16.3738)}

# Thresholds for a furnished flat that may have stood empty.
COLD_MIN_C = 5.0  # night low at or under this: the flat should be warm on arrival
FROST_MIN_C = 0.0
HEAT_MAX_C = 28.0
STORM_GUST_KMH = 65.0
HEAVY_RAIN_MM = 15.0
SNOW_CM = 1.0

# (city, first day, last day, hour bucket) -> days. Open-Meteo updates hourly at most.
_cache: dict[tuple[str, date, date, str], list[dict[str, Any]]] = {}

_WMO = {
    0: "clear",
    1: "mostly clear",
    2: "partly cloudy",
    3: "overcast",
    45: "fog",
    48: "freezing fog",
    51: "light drizzle",
    53: "drizzle",
    55: "heavy drizzle",
    56: "freezing drizzle",
    57: "freezing drizzle",
    61: "light rain",
    63: "rain",
    65: "heavy rain",
    66: "freezing rain",
    67: "freezing rain",
    71: "light snow",
    73: "snow",
    75: "heavy snow",
    77: "snow grains",
    80: "rain showers",
    81: "rain showers",
    82: "heavy rain showers",
    85: "snow showers",
    86: "heavy snow showers",
    95: "thunderstorm",
    96: "thunderstorm with hail",
    99: "thunderstorm with hail",
}


def mode(services: Any) -> str:
    return getattr(services.settings, "weather_mode", "fixture")


async def forecast(services: Any, city: str, first: date, last: date) -> list[dict[str, Any]]:
    """Days from ``first`` to ``last`` inclusive. Missing days are left out."""
    source = mode(services)
    if source == "off" or last < first:
        return []
    if source == "live":
        return await _live(services, city, first, last)
    return _fixture(services, city, first, last)


def _fixture(services: Any, city: str, first: date, last: date) -> list[dict[str, Any]]:
    path = services.settings.config_path / "weather.fixture.json"
    try:
        doc = json.loads(path.read_text())
    except (OSError, ValueError):
        return []
    days = doc.get("cities", {}).get(city, {})
    out = []
    d = first
    while d <= last:
        if row := days.get(d.isoformat()):
            out.append({"date": d.isoformat(), **row})
        d += timedelta(days=1)
    return out


async def _live(services: Any, city: str, first: date, last: date) -> list[dict[str, Any]]:
    coords = COORDS.get(city)
    if coords is None:
        return []
    bucket = services.now().strftime("%Y-%m-%dT%H")
    key = (city, first, last, bucket)
    if key in _cache:
        return _cache[key]
    try:
        r = await services.http.get(
            OPEN_METEO,
            params={
                "latitude": coords[0],
                "longitude": coords[1],
                "daily": ",".join(
                    (
                        "weather_code",
                        "temperature_2m_min",
                        "temperature_2m_max",
                        "precipitation_sum",
                        "snowfall_sum",
                        "wind_gusts_10m_max",
                    )
                ),
                "timezone": "Europe/Berlin",
                "start_date": first.isoformat(),
                "end_date": last.isoformat(),
            },
            timeout=10,
        )
        r.raise_for_status()
        daily = r.json().get("daily") or {}
    except (httpx.HTTPError, ValueError) as exc:
        log.warning("Weather forecast failed: %s", type(exc).__name__)
        return []
    out = []
    for i, day in enumerate(daily.get("time") or []):

        def at(name: str, i: int = i) -> float | None:
            values = daily.get(name) or []
            return values[i] if i < len(values) else None

        out.append(
            {
                "date": day,
                "min_c": at("temperature_2m_min"),
                "max_c": at("temperature_2m_max"),
                "precip_mm": at("precipitation_sum") or 0.0,
                "snow_cm": at("snowfall_sum") or 0.0,
                "gust_kmh": at("wind_gusts_10m_max") or 0.0,
                "summary": _WMO.get(int(at("weather_code") or 0), "mixed"),
            }
        )
    _cache[key] = out
    return out


def assess(days: list[dict[str, Any]]) -> dict[str, Any]:
    """Signals for the given days, with the numbers behind them."""
    if not days:
        return {"signals": [], "min_c": None, "max_c": None, "summary": "No forecast available."}
    lows = [d["min_c"] for d in days if d.get("min_c") is not None]
    highs = [d["max_c"] for d in days if d.get("max_c") is not None]
    low = min(lows) if lows else None
    high = max(highs) if highs else None
    precip = max((d.get("precip_mm") or 0.0) for d in days)
    snow = max((d.get("snow_cm") or 0.0) for d in days)
    gust = max((d.get("gust_kmh") or 0.0) for d in days)
    signals: list[str] = []
    if low is not None and low <= COLD_MIN_C:
        signals.append("cold")
    if low is not None and low <= FROST_MIN_C:
        signals.append("frost")
        if precip > 0 or snow > 0:
            signals.append("ice")
    if snow >= SNOW_CM:
        signals.append("snow")
    if high is not None and high >= HEAT_MAX_C:
        signals.append("heat")
    if gust >= STORM_GUST_KMH:
        signals.append("storm")
    if precip >= HEAVY_RAIN_MM:
        signals.append("heavy_rain")
    parts = []
    if low is not None and high is not None:
        parts.append(f"{_c(low)} to {_c(high)}")
    words = sorted({d.get("summary") for d in days if d.get("summary")})
    if words:
        parts.append(", ".join(words))
    if snow >= SNOW_CM:
        parts.append(f"up to {snow:.0f} cm snow")
    if gust >= STORM_GUST_KMH:
        parts.append(f"gusts to {gust:.0f} km/h")
    return {
        "signals": signals,
        "min_c": low,
        "max_c": high,
        "precip_mm": precip,
        "snow_cm": snow,
        "gust_kmh": gust,
        "summary": "; ".join(parts) or "Forecast without detail.",
    }


def _c(value: float) -> str:
    return f"{value:.0f} °C".replace("-", "−")
