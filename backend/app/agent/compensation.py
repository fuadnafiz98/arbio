"""Compensation proposals from how bad the problem was and how long it lasted (section 11).

A threat of a bad review does not change the amount: this function never sees it.
"""

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

WORDS = {
    "a": 1,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "eine": 1,
    "einen": 1,
    "zwei": 2,
    "drei": 3,
}

_CONFIG_PATH = Path(__file__).resolve().parents[2] / "config" / "compensation.json"


def _load_severity() -> dict[str, float]:
    if _CONFIG_PATH.exists():
        data = json.loads(_CONFIG_PATH.read_text())
        return {k: float(v) for k, v in (data.get("severity_shares") or {}).items()}
    return {
        "heating": 1.0,
        "boiler": 1.0,
        "hot_water": 0.5,
        "pests": 1.0,
        "mould": 0.5,
        "internet": 0.25,
        "dirty_flat": 0.25,
        "washing_machine": 0.15,
        "door": 0.5,
        "other": 0.2,
    }


# Share of the nightly rate per affected night, by what was lost (loaded from config/compensation.json).
SEVERITY = _load_severity()


@dataclass
class Proposal:
    amount_eur: float
    basis: str
    guest_asked_eur: float | None


def affected_nights(text: str, default: int = 1) -> int:
    m = re.search(
        r"\b(\d+|a|one|two|three|four|eine|einen|zwei|drei)\s+(?:night|nacht|nächte)", text.lower()
    )
    if not m:
        return default
    word = m.group(1)
    return int(word) if word.isdigit() else WORDS.get(word, default)


def guest_asked(text: str, total: float | None) -> float | None:
    if m := re.search(r"(\d{1,3})\s*%", text):
        return round((total or 0) * int(m.group(1)) / 100, 2) if total else None
    if m := re.search(r"(\d{2,4})\s*(?:eur|€|euro)", text.lower()):
        return float(m.group(1))
    return None


def propose(
    stay: dict[str, Any],
    *,
    family: str | None,
    text: str,
    extras: list[dict[str, Any]] | None = None,
) -> Proposal:
    total = float(stay.get("total_price") or 0)
    nights = max(1, int(stay.get("nights") or 1))
    nightly = float(stay.get("nightly_rate") or 0) or (round(total / nights, 2) if total else 0.0)
    asked = guest_asked(text, total)
    low = text.lower()
    if re.search(r"parking|garage|parkplatz", low) and extras:
        garage = next((e for e in extras if "garage" in (e.get("name") or "").lower()), None)
        if garage:
            return Proposal(
                float(garage["amount"]),
                f"Refund of the unused garage booking ({garage['amount']} EUR)",
                asked,
            )
    key = family if family in SEVERITY else "other"
    if re.search(r"heating|heizung|cold", low):
        key = "heating"
    count = affected_nights(text, default=1)
    share = SEVERITY[key]
    amount = round(nightly * share * count)
    basis = f"{count} night{'s' if count != 1 else ''} affected by {key.replace('_', ' ')}; {int(share * 100)} % of the nightly rate of {nightly:.0f} EUR"
    return Proposal(float(amount), basis, asked)
