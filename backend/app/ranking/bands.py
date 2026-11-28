"""Fixed ranking bands in code — cannot be learned away (plan section 7).

Band 1: Stuck or unsafe (at the door, no usable flat tonight, danger, acute health)
Band 2: About to be stuck (arrival within 24h with a known blocker)
Band 3: A problem during the stay
Band 4: Before arrival
Band 5: After the stay
"""

from datetime import datetime
from typing import Any

from app.rules.snapshot import FactSnapshot

BAND_LABELS: dict[int, str] = {
    1: "Stuck or unsafe",
    2: "About to be stuck",
    3: "A problem during the stay",
    4: "Before arrival",
    5: "After the stay",
}


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or value is None or value == "unknown":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def case_band(snap: FactSnapshot) -> tuple[int, list[str]]:
    """Compute ``(band 1..5, reasons)`` purely from the fact snapshot."""
    reasons: list[str] = []

    # Band 1: Stuck or unsafe
    if snap.get("case.danger") is True:
        reasons.append("danger flagged")
        return 1, reasons
    if snap.get("guest.at_door") is True and (
        snap.get("lock.reachable") is False or snap.get("case.no_access") is True
    ):
        if snap.get("lock.reachable") is False:
            reasons.append("at the door, lock not responding")
        else:
            reasons.append("guest at the door and cannot get in")
        return 1, reasons
    if snap.get("case.no_access") is True:
        reasons.append("guest cannot get into the flat")
        return 1, reasons
    if snap.get("case.nowhere_to_sleep") is True:
        reasons.append("no usable flat tonight")
        return 1, reasons
    if snap.get("case.health") is True and snap.get("stay.phase") == "during_stay":
        reasons.append("acute health issue during stay")
        return 1, reasons

    # Band 2: About to be stuck — arrival within 24 hours with a known blocker
    mins_to_arr = _num(snap.get("stay.minutes_to_arrival"))
    arriving_soon = mins_to_arr is not None and -120 <= mins_to_arr <= 24 * 60
    battery = _num(snap.get("lock.battery_pct"))
    blockers: list[str] = []
    if battery is not None and battery < 20:
        blockers.append(f"lock battery at {int(battery)} %")
    if snap.get("stay.double_booked") is True:
        blockers.append("flat is double-booked")
    if snap.get("backup_key.code_status") == "conflicting":
        blockers.append("backup key code is conflicting")
    if snap.get("fault.open_in_building") is True:
        blockers.append("open building fault before arrival")
    if arriving_soon and blockers:
        reasons.append("arrival within 24h: " + "; ".join(blockers))
        return 2, reasons

    # Band 3 / 4 / 5 by stay phase
    phase = snap.get("stay.phase")
    if phase == "before_arrival":
        reasons.append("question or request before arrival")
        return 4, reasons
    if phase == "after_stay":
        reasons.append("after the stay")
        return 5, reasons
    reasons.append("problem during the stay")
    return 3, reasons


def ticket_own_band(ticket: dict[str, Any], now: datetime) -> tuple[int, list[str]]:
    """Band for a ticket with no linked cases yet (e.g. a preventive job), from its deadline."""
    deadlines = [
        d for d in (ticket.get("answer_by"), ticket.get("decide_by"), ticket.get("due_at")) if d
    ]
    if not deadlines:
        return 4, ["no deadline yet"]
    nearest = min(deadlines)
    mins = (nearest - now).total_seconds() / 60.0
    if mins <= 120:
        return 1, ["ticket deadline overdue or within 2 hours"]
    if mins <= 24 * 60:
        return 2, ["ticket deadline within 24 hours"]
    if mins <= 72 * 60:
        return 3, ["ticket deadline within 72 hours"]
    return 4, ["upcoming ticket"]
