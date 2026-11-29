"""Goal keys: one open ticket per goal.

A key is derived from the thing and the action, for example
``unit:kanalblick-loft:washing_machine:repair``, so a new need links to an open job
for the same goal instead of creating a second one.
"""

import re
import unicodedata

# Words in a job name or a need -> the thing it is about. First match wins.
THINGS: list[tuple[str, str]] = [
    (r"mould|mold|schimmel", "mould"),
    (r"bed ?bug|bites|wanzen|pest|insect", "pests"),
    (r"smoke detector|rauchmelder", "smoke_detector"),
    (r"washing machine|waschmaschine|washer", "washing_machine"),
    (r"dryer|trockner", "dryer"),
    (r"lock batter|battery|batterie", "lock_battery"),
    (r"key ?box|keybox|backup key|schlüssel", "key_box"),
    (r"boiler|gastherme|therme|f\.28", "boiler"),
    (r"electric heater|heizlüfter", "electric_heater"),
    (
        r"heating|heizung|radiator|warm water|hot water|warmwasser"
        r"|shower is (ice )?cold|cold shower",
        "heating",
    ),
    (r"router|wifi|wi-fi|wlan|internet", "internet"),
    (r"toilet[^.!?]{0,55}overflow|wc[^.!?]{0,55}übergelaufen", "toilet_overflow"),
    (r"drain|abfluss|clog", "drain"),
    (r"dehumidifier|entfeuchter", "dehumidifier"),
    (r"towel|handtuch", "towels"),
    (r"bed linen|beds? (are |is )?not made|unmade bed|sofa bed", "beds"),
    (r"trash|rubbish|müll|garbage", "trash"),
    (r"garage|remote", "garage"),
    (r"terrace furniture", "terrace_furniture"),
    (r"door|keypad|lock", "door"),
    (r"baby cot|travel cot|cot\b|reisebett", "baby_cot"),
    (r"high chair|seggiolone|hochstuhl", "high_chair"),
]

ACTIONS: list[tuple[str, str]] = [
    (r"departure clean", "departure_clean"),
    (r"clean|reinig|putz", "clean"),
    (r"replace|tausch|swap", "replace"),
    (r"change smart lock batter", "replace"),
    (r"check|prüf|verify", "check"),
    (r"bring|place|deliver|store", "deliver"),
]

TRADES = {
    "washing_machine": "appliance",
    "dryer": "appliance",
    "smoke_detector": "handyman",
    "lock_battery": "handyman",
    "key_box": "handyman",
    "boiler": "heating",
    "heating": "heating",
    "electric_heater": "handyman",
    "internet": "electrical",
    "drain": "plumbing",
    "toilet_overflow": "plumbing",
    "active_water_leak": "plumbing",
    "dehumidifier": "handyman",
    "mould": "cleaning",
    "pests": "pest_control",
    "towels": "cleaning",
    "beds": "cleaning",
    "trash": "cleaning",
    "terrace_furniture": "handyman",
    "door": "locksmith",
    "baby_cot": "cleaning",
    "high_chair": "cleaning",
}


def slugify(name: str) -> str:
    text = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def thing_of(text: str) -> str | None:
    low = text.lower()
    for pattern, thing in THINGS:
        if re.search(pattern, low):
            return thing
    return None


def action_of(text: str, default: str = "repair") -> str:
    low = text.lower()
    for pattern, action in ACTIONS:
        if re.search(pattern, low):
            return action
    return default


def unit_goal(unit_slug: str, thing: str, action: str) -> str:
    return f"unit:{unit_slug}:{thing}:{action}"


def for_pack_job(name: str, department: str, unit_slug: str, reservation_id: str | None) -> str:
    action = action_of(name, "clean" if department == "housekeeping" else "repair")
    if action == "departure_clean" and reservation_id:
        return f"reservation:{reservation_id}:departure_clean"
    thing = thing_of(name) or ("flat" if department == "housekeeping" else "other")
    if action == "deliver":
        action = "repair" if "repair" in name.lower() else action
    if "repair" in name.lower():
        action = "repair"
    return unit_goal(unit_slug, thing, action)


def trade_for(text: str, department: str | None = None) -> str:
    if department == "housekeeping":
        return "cleaning"
    candidate = text.strip().lower()
    thing = candidate if candidate in TRADES else thing_of(text)
    if thing == "mould" and re.search(r"paint|treat", candidate):
        return "painting"
    return TRADES.get(thing or "", "handyman")
