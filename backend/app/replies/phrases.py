"""The phrase table: the offline drafter.

Each point key renders to one sentence in English and German. A point whose fact is
not ``confirmed`` renders from the hedged table, so a claimed or conflicting fact is
never stated as true by construction; a sentence that would contain something the
brief says must not be said is replaced by the hedge, without the value. Times in the
params are ISO strings and render as Berlin-local "HH:MM" (with the day when it is not
today); amounts render as "121 EUR". Other languages fall back to English, which the
language check then sends to a person.
"""

import re
from datetime import date, datetime, time
from typing import Any

from app.replies.brief import POINT_KEYS, Brief, Point
from app.replies.checks import BERLIN, NON_FACT_KEYS, parse_iso

LANGUAGES = ("en", "de")
TAIL_KEYS = ("ask_if_solved", "next_update")

# key -> language -> variants, the first whose placeholders are all filled is used.
PHRASES: dict[str, dict[str, list[str]]] = {
    "ack": {
        "en": ["Thank you for your message."],
        "de": ["Danke für Ihre Nachricht."],
    },
    "apology": {
        "en": ["We are sorry about {what}.", "We are sorry about this."],
        "de": ["Das mit {what} tut uns leid.", "Das tut uns leid."],
    },
    "planned_work": {
        "en": [
            "The building management is doing planned work on {what} {today}until about "
            "{until}, according to {source}.",
            "The building management is doing planned work on {what} {today}until about {until}.",
            "The building management is doing planned work on {what}, according to {source}.",
        ],
        "de": [
            "Die Hausverwaltung führt {heute}bis etwa {until} geplante Arbeiten durch "
            "(betroffen: {what}), laut {source}.",
            "Die Hausverwaltung führt {heute}bis etwa {until} geplante Arbeiten durch "
            "(betroffen: {what}).",
            "Die Hausverwaltung führt geplante Arbeiten durch (betroffen: {what}), laut {source}.",
        ],
    },
    "estimate_unconfirmed": {
        "en": [
            "You mentioned the notice now says {claimed}. We are checking this with {owner} and "
            "will confirm it; until then we cannot say it is certain.",
            "You mentioned the notice now says {claimed}. We are checking this and will confirm "
            "it; until then we cannot say it is certain.",
        ],
        "de": [
            "Sie schreiben, dass auf dem Aushang jetzt {claimed} steht. Wir prüfen das mit "
            "{owner} und bestätigen es Ihnen; bis dahin können wir es nicht als sicher sagen.",
            "Sie schreiben, dass auf dem Aushang jetzt {claimed} steht. Wir prüfen das und "
            "bestätigen es Ihnen; bis dahin können wir es nicht als sicher sagen.",
        ],
    },
    "estimate_confirmed": {
        "en": ["We expect {what} to be working again by {eta}."],
        "de": ["Wir rechnen damit, dass {what} bis {eta} wieder funktioniert."],
    },
    "fault_resolved": {
        "en": ["The problem with {what} has been fixed."],
        "de": ["Das Problem ({what}) ist behoben."],
    },
    "next_update": {
        "en": ["We will update you by {at} at the latest."],
        "de": ["Wir melden uns spätestens bis {at} wieder bei Ihnen."],
    },
    "vendor_requested": {
        "en": ["We have asked {who} to take care of {what}."],
        "de": ["Wir haben {who} beauftragt (Auftrag: {what})."],
    },
    "lock_report_received": {
        "en": ["We have received your report about the lock."],
        "de": ["Wir haben Ihre Meldung zum Türschloss erhalten."],
    },
    "lock_review_pending": {
        "en": ["We sent the lock report to our team for review."],
        "de": ["Wir haben die Meldung zum Türschloss zur Prüfung an unser Team weitergeleitet."],
    },
    "work_report_received": {
        "en": ["We have received your report."],
        "de": ["Wir haben Ihre Meldung erhalten."],
    },
    "work_review_pending": {
        "en": ["We sent your report to our team for review."],
        "de": ["Wir haben Ihre Meldung zur Prüfung an unser Team weitergeleitet."],
    },
    "repair_estimate_requested": {
        "en": ["We asked {who} for a written repair estimate."],
        "de": ["Wir haben {who} um einen schriftlichen Kostenvoranschlag gebeten."],
    },
    "leak_assessment_requested": {
        "en": ["We’ve asked a technician to assess the water leak. Please meet them at the door."],
        "de": [
            "Wir haben einen Techniker gebeten, das Wasserleck zu prüfen. Bitte empfangen Sie ihn an der Tür."
        ],
    },
    "vendor_completed": {
        "en": ["The technician has completed the work."],
        "de": ["Der Techniker hat die Arbeiten erledigt."],
    },
    "repair_confirmation_pending": {
        "en": [
            "The repair visit is complete. Could you confirm whether the repair solved the problem?"
        ],
        "de": [
            "Der Reparaturtermin ist abgeschlossen. Können Sie bestätigen, ob das Problem behoben ist?"
        ],
    },
    "vendor_booked": {
        "en": ["{who} will come for {what} at {when}.", "{who} will come at {when}."],
        "de": [
            "{who} kommt wegen {what} vorbei, geplant ist {when}.",
            "{who} kommt vorbei, geplant ist {when}.",
        ],
    },
    "cleaner_coming": {
        "en": [
            "A cleaner will come at {when} and bring {items}.",
            "A cleaner will come at {when}.",
        ],
        "de": [
            "Eine Reinigungskraft kommt um {when} und bringt {items}.",
            "Eine Reinigungskraft kommt um {when}.",
        ],
    },
    "equipment_out_of_order": {
        "en": [
            "The {item} is out of order ({note}). We are sorry that we told you otherwise.",
            "The {item} is out of order. We are sorry that we told you otherwise.",
        ],
        "de": [
            "{item_de} ist leider außer Betrieb ({note}). Es tut uns leid, dass wir Ihnen etwas "
            "anderes gesagt haben.",
            "{item_de} ist leider außer Betrieb. Es tut uns leid, dass wir Ihnen etwas anderes "
            "gesagt haben.",
        ],
    },
    "outside_suggestion": {
        "en": [
            "According to their website, {name} {detail} ({url}).",
            "According to their website, {name} {detail}.",
        ],
        "de": [
            "Laut ihrer Website: {name} {detail} ({url}).",
            "Laut ihrer Website: {name} {detail}.",
        ],
    },
    "credential": {
        "en": ["Here is your {kind}: {handle} ({location})", "Here is your {kind}: {handle}"],
        "de": ["Hier ist Ihr {kind}: {handle} ({location})", "Hier ist Ihr {kind}: {handle}"],
    },
    "entry_steps": {
        "en": ["How to get in: {steps}."],
        "de": ["So kommen Sie hinein: {steps}."],
    },
    "fact_answer": {
        "en": ["{label}: {value}."],
        "de": ["{label}: {value}."],
    },
    "unknown_finding_out": {
        "en": [
            "We do not know yet about {topic}; we are finding out and will tell you by {by}.",
            "We do not know yet about {topic}; we are finding out and will tell you.",
        ],
        "de": [
            "Zu {topic} wissen wir noch nichts Genaues; wir klären das und melden uns bis {by}.",
            "Zu {topic} wissen wir noch nichts Genaues; wir klären das und melden uns.",
        ],
    },
    "compensation_pending": {
        "en": [
            "We are reviewing a compensation for you and will tell you the result by {by}.",
            "We are reviewing a compensation for you and will tell you the result.",
        ],
        "de": [
            "Wir prüfen eine Entschädigung für Sie und teilen Ihnen das Ergebnis bis {by} mit.",
            "Wir prüfen eine Entschädigung für Sie und teilen Ihnen das Ergebnis mit.",
        ],
    },
    "compensation_granted": {
        "en": [
            "We have arranged a {kind} of {amount} for you.",
            "We have arranged {amount} for you.",
        ],
        "de": [
            "Wir haben für Sie eine {kind} über {amount} veranlasst.",
            "Wir haben für Sie {amount} veranlasst.",
        ],
    },
    "consent_request": {"en": ["{question}"], "de": ["{question}"]},
    "move_offer": {
        "en": [
            "We can offer you {unit_name} from {from} to {to} ({note}). Would you like to move?",
            "We can offer you {unit_name} from {from} to {to}. Would you like to move?",
        ],
        "de": [
            "Wir können Ihnen {unit_name} vom {from} bis {to} anbieten ({note}). Möchten Sie "
            "umziehen?",
            "Wir können Ihnen {unit_name} vom {from} bis {to} anbieten. Möchten Sie umziehen?",
        ],
    },
    "move_done": {
        "en": ["Your stay is now in {unit_name} from {from} to {to}."],
        "de": ["Ihr Aufenthalt ist jetzt in {unit_name} vom {from} bis {to}."],
    },
    "cancel_done": {
        "en": [
            "Your booking is cancelled and {amount} will be refunded.",
            "Your booking is cancelled.",
        ],
        "de": [
            "Ihre Buchung ist storniert, {amount} werden erstattet.",
            "Ihre Buchung ist storniert.",
        ],
    },
    "person_coming": {
        "en": ["{who} is on the way and should be with you by {eta}.", "{who} is on the way."],
        "de": ["{who} ist unterwegs und sollte bis {eta} bei Ihnen sein.", "{who} ist unterwegs."],
    },
    "repair_authorized": {
        "en": ["We’ve given {who} the go-ahead to fix it."],
        "de": ["Wir haben {who} die Reparatur freigegeben."],
    },
    "repair_work_reported": {
        "en": ["The technician has reported completing the repair."],
        "de": ["Der Reparaturdienst hat die Arbeiten als abgeschlossen gemeldet."],
    },
    "ask_if_solved": {
        "en": ["Please let us know if this solves it."],
        "de": ["Bitte geben Sie uns Bescheid, ob das Problem damit gelöst ist."],
    },
    "handover": {
        "en": ["I have passed this to our {team}, who will take it from here."],
        "de": ["Ich habe das an unser {team} weitergegeben, das sich jetzt darum kümmert."],
    },
    "clarify": {"en": ["{question}"], "de": ["{question}"]},
    "access_change": {
        "en": ["Please note: {what} changes from {from}."],
        "de": ["Bitte beachten Sie: {what} ändert sich ab {from}."],
    },
    "inventory_in_room": {
        "en": [
            "Yes, {item} is available in your apartment ({location}).",
            "Yes, {item} is already available in your apartment.",
        ],
        "de": [
            "Ja, {item} ist in Ihrer Wohnung vorhanden ({location}).",
            "Ja, {item} ist bereits in Ihrer Wohnung vorhanden.",
        ],
    },
    "inventory_pending_approval": {
        "en": [
            "We have {item} available on request and are checking with the property owner for approval. We will update you by {by}.",
            "We have {item} available on request and are checking with the property owner for approval.",
        ],
        "de": [
            "Wir haben {item} auf Anfrage verfügbar und holen gerade die Freigabe des Eigentümers ein. Wir melden uns bis {by} bei Ihnen.",
            "Wir haben {item} auf Anfrage verfügbar und holen gerade die Freigabe des Eigentümers ein.",
        ],
    },
    "inventory_approved_pickup": {
        "en": [
            "Good news: the property owner approved your request for {item}. You can find it at {location}.",
            "Good news: the property owner approved your request for {item}.",
        ],
        "de": [
            "Gute Nachrichten: Der Eigentümer hat Ihre Anfrage für {item} freigegeben. Sie finden es hier: {location}.",
            "Gute Nachrichten: Der Eigentümer hat Ihre Anfrage für {item} freigegeben.",
        ],
    },
    "inventory_approved_delivery": {
        "en": [
            "Good news: the property owner approved your request for {item}, and we are arranging delivery to your apartment."
        ],
        "de": [
            "Gute Nachrichten: Der Eigentümer hat Ihre Anfrage für {item} freigegeben, und wir organisieren die Lieferung in Ihre Wohnung."
        ],
    },
    "inventory_declined": {
        "en": [
            "Unfortunately, the property owner could not approve {item} ({reason}).",
            "Unfortunately, the property owner could not approve {item} at this time.",
        ],
        "de": [
            "Leider konnte der Eigentümer {item} nicht freigeben ({reason}).",
            "Leider konnte der Eigentümer {item} derzeit nicht freigeben.",
        ],
    },
    "inventory_unavailable": {
        "en": [
            "Unfortunately, {item} is currently not available ({reason}).",
            "Unfortunately, {item} is currently out of stock.",
        ],
        "de": [
            "Leider ist {item} derzeit nicht verfügbar ({reason}).",
            "Leider ist {item} derzeit nicht vorrätig.",
        ],
    },
    "inventory_restock": {
        "en": [
            "We are sorry, the {item} should have been in the apartment. We are bringing a fresh set to you by {by}.",
            "We are sorry, the {item} should have been in the apartment. We are bringing a fresh set to you.",
        ],
        "de": [
            "Entschuldigung, das hätte in der Wohnung sein sollen ({item}). Wir bringen Ihnen bis {by} einen frischen Satz vorbei.",
            "Entschuldigung, das hätte in der Wohnung sein sollen ({item}). Wir bringen Ihnen einen frischen Satz vorbei.",
        ],
    },
    "tip": {"en": ["{text}"], "de": ["{text}"]},
    "custom": {"en": ["{text}"], "de": ["{text}"]},
}

# What a point says when its fact is not confirmed. Values that are the claim itself are
# either left out or carried next to a hedge word in the same sentence.
HEDGED: dict[str, dict[str, list[str]]] = {
    "planned_work": {
        "en": [
            "According to {source}, there is planned work on {what} {today}until about {until}; "
            "this is not confirmed yet and we are checking it.",
            "We have heard about planned work on {what}; this is not confirmed yet and we are "
            "checking it.",
        ],
        "de": [
            "Laut {source} gibt es {heute}bis etwa {until} geplante Arbeiten (betroffen: {what}); "
            "das ist noch nicht bestätigt, wir prüfen es.",
            "Wir haben von geplanten Arbeiten gehört (betroffen: {what}); das ist noch nicht "
            "bestätigt, wir prüfen es.",
        ],
    },
    "estimate_confirmed": {
        "en": [
            "The current estimate for {what} is {eta}, but it is not confirmed yet; we are "
            "checking it."
        ],
        "de": [
            "Die aktuelle Schätzung ({what}) ist {eta}, sie ist aber noch nicht bestätigt; wir "
            "prüfen das."
        ],
    },
    "fault_resolved": {
        "en": [
            "We have been told that the problem with {what} is fixed, but it is not confirmed "
            "yet; please tell us if it is not."
        ],
        "de": [
            "Uns wurde gemeldet, dass das Problem ({what}) behoben ist; das ist noch nicht "
            "bestätigt, bitte sagen Sie uns Bescheid, falls nicht."
        ],
    },
    "vendor_booked": {
        "en": [
            "{who} has said they can come at {when}; this is not confirmed yet and we are "
            "checking it."
        ],
        "de": [
            "{who} hat angeboten, um {when} zu kommen; das ist noch nicht bestätigt, wir prüfen es."
        ],
    },
    "vendor_requested": {
        "en": ["We are checking who can take care of {what}."],
        "de": ["Wir prüfen, wer sich um {what} kümmern kann."],
    },
    "cleaner_coming": {
        "en": ["We are checking when a cleaner can come; it is not confirmed yet."],
        "de": ["Wir prüfen, wann eine Reinigungskraft kommen kann; das ist noch nicht bestätigt."],
    },
    "equipment_out_of_order": {
        "en": [
            "You told us the {item} is not working. We are checking this and will come back to you."
        ],
        "de": [
            "Sie schreiben, dass {item_de_lower} nicht funktioniert. Wir prüfen das und melden uns."
        ],
    },
    "credential": {
        "en": ["We are double-checking your {kind} and will send it once it is confirmed."],
        "de": ["Wir prüfen Ihren {kind} noch einmal und schicken ihn, sobald er bestätigt ist."],
    },
    "entry_steps": {
        "en": ["We are checking the way in for you and will confirm it."],
        "de": ["Wir prüfen den Zugang für Sie und bestätigen ihn."],
    },
    "fact_answer": {
        "en": [
            "We are checking the {label} and will confirm it; we cannot say it for certain yet."
        ],
        "de": [
            "Wir prüfen das noch ({label}) und bestätigen es Ihnen; im Moment können wir es "
            "nicht sicher sagen."
        ],
    },
    "compensation_granted": {
        "en": ["We are checking a compensation for you; it is not confirmed yet."],
        "de": ["Wir prüfen eine Entschädigung für Sie; sie ist noch nicht bestätigt."],
    },
    "move_offer": {
        "en": ["We are checking whether {unit_name} is free for you; it is not confirmed yet."],
        "de": ["Wir prüfen, ob {unit_name} für Sie frei ist; das ist noch nicht bestätigt."],
    },
    "move_done": {
        "en": ["We are checking your move to {unit_name}; it is not confirmed yet."],
        "de": ["Wir prüfen Ihren Umzug nach {unit_name}; das ist noch nicht bestätigt."],
    },
    "cancel_done": {
        "en": ["We are checking the cancellation; it is not confirmed yet."],
        "de": ["Wir prüfen die Stornierung; sie ist noch nicht bestätigt."],
    },
    "person_coming": {
        "en": [
            "{who} should be with you by about {eta}, but this is not confirmed yet; we are "
            "checking it."
        ],
        "de": [
            "{who} sollte etwa bis {eta} bei Ihnen sein, das ist aber noch nicht bestätigt; wir "
            "prüfen es."
        ],
    },
    "access_change": {
        "en": [
            "We have heard that {what} may change; this is not confirmed yet and we are "
            "checking it."
        ],
        "de": [
            "Wir haben gehört, dass sich {what} ändern könnte; das ist noch nicht bestätigt, "
            "wir prüfen es."
        ],
    },
}
GENERIC_HEDGE = {
    "en": "We are still checking this and will confirm it.",
    "de": "Das prüfen wir noch und bestätigen es Ihnen.",
}
GREETING = {"en": ("Hi {name},", "Hello,"), "de": ("Hallo {name},", "Guten Tag,")}
PROMISE = {"en": "{text} (by {due}).", "de": "{text} (bis {due})."}

WEEKDAY = {
    "en": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"],
    "de": ["Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag"],
}
MONTH_EN = [
    "January", "February", "March", "April", "May", "June", "July", "August", "September",
    "October", "November", "December",
]  # fmt: skip

# English term -> (German noun, article). Params stay English; German text translates them.
GLOSSARY_DE: dict[str, tuple[str, str | None]] = {
    "heating": ("Heizung", "die"),
    "hot water": ("Warmwasser", "das"),
    "heating and hot water": ("Heizung und Warmwasser", None),
    "hot water and heating": ("Warmwasser und Heizung", None),
    "water": ("Wasser", "das"),
    "electricity": ("Strom", "der"),
    "lift": ("Aufzug", "der"),
    "elevator": ("Aufzug", "der"),
    "washing machine": ("Waschmaschine", "die"),
    "dryer": ("Trockner", "der"),
    "dishwasher": ("Spülmaschine", "die"),
    "wifi": ("WLAN", "das"),
    "router": ("Router", "der"),
    "shower": ("Dusche", "die"),
    "door lock": ("Türschloss", "das"),
    "lock": ("Türschloss", "das"),
    "smart lock": ("Türschloss", "das"),
    "key box": ("Schlüsselbox", "die"),
    "garage remote": ("Garagen-Fernbedienung", "die"),
    "towels": ("Handtücher", None),
    "bed linen": ("Bettwäsche", "die"),
    "cleaning": ("Reinigung", "die"),
    "refund": ("Rückerstattung", "die"),
    "partial refund": ("Teilerstattung", "die"),
    "credit": ("Gutschrift", "die"),
    "voucher": ("Gutschrift", "die"),
    "door code": ("Türcode", "der"),
    "wifi password": ("WLAN-Passwort", "das"),
    "key box code": ("Schlüsselbox-Code", "der"),
    "backup key box code": ("Code der Ersatzschlüsselbox", "der"),
    "building door code": ("Haustür-Code", "der"),
    "pickup code": ("Abholcode", "der"),
    "garage code": ("Garagencode", "der"),
    "building management": ("Hausverwaltung", "die"),
}
CREDENTIAL_KIND = {
    "door_code": "door code",
    "door code": "door code",
    "wifi": "wifi password",
    "key_box": "key box code",
    "key box": "key box code",
    "backup_key": "backup key box code",
    "backup key": "backup key box code",
    "building_code": "building door code",
    "building code": "building door code",
    "pickup_code": "pickup code",
    "pickup code": "pickup code",
    "garage": "garage code",
}
TEAMS = {
    "guest_comm": ("guest team", "Gäste-Team"),
    "property_management": ("property team", "Objekt-Team"),
    "field_ops": ("team on site", "Team vor Ort"),
    "central_ops": ("operations team", "Operations-Team"),
    "guest_experience": ("guest experience team", "Guest-Experience-Team"),
    "finops": ("finance team", "Finanz-Team"),
}
TIME_KEYS = {"until", "eta", "at", "when", "by", "from", "to", "claimed", "due"}

_PLACEHOLDER = re.compile(r"\{(\w+)\}")


# ----------------------------------------------------------------------------- formatting


def fmt_date(d: date, lang: str) -> str:
    if lang == "de":
        return f"{WEEKDAY['de'][d.weekday()]}, {d.day}.{d.month}."
    return f"{WEEKDAY['en'][d.weekday()]} {d.day} {MONTH_EN[d.month - 1]}"


def fmt_when(value: Any, lang: str, now: datetime) -> str | None:
    """An ISO time as the guest reads it: "16:00" today, with the day otherwise."""
    parsed = parse_iso(value)
    if parsed is None:
        return None
    if not isinstance(parsed, datetime):
        return fmt_date(parsed, lang)
    local = parsed.astimezone(BERLIN)
    hhmm = local.strftime("%H:%M")
    clock = f"{hhmm} Uhr" if lang == "de" else hhmm
    if local.date() == now.astimezone(BERLIN).date():
        return clock
    if local.time() == time(0, 0):
        return fmt_date(local.date(), lang)
    if lang == "de":
        return f"{fmt_date(local.date(), lang)}, {clock}"
    return f"{clock} on {fmt_date(local.date(), lang)}"


def fmt_amount(value: Any, lang: str) -> str:
    try:
        n = float(str(value).replace("EUR", "").replace("€", "").replace(",", ".").strip())
    except ValueError:
        return str(value)
    text = f"{n:.0f}" if n.is_integer() else f"{n:.2f}"
    if lang == "de":
        text = text.replace(".", ",")
    return f"{text} EUR"


def _strip_article(value: str) -> str:
    return re.sub(r"^(the|a|an)\s+", "", value.strip(), flags=re.I)


def de_term(value: str, article: bool = False) -> str:
    """German for a known English term; unknown terms are kept as they are."""
    key = _strip_article(value).lower()
    if key not in GLOSSARY_DE:
        return value
    noun, art = GLOSSARY_DE[key]
    return f"{art} {noun}" if article and art else noun


def _looks_english(value: str) -> bool:
    return bool(re.search(r"\b(the|a|an|of|is|with|and|not|our|your)\b", value, re.I))


def team_name(value: str, lang: str) -> str:
    for prefix, (en, de) in TEAMS.items():
        if value.startswith(prefix):
            return de if lang == "de" else en
    return value


def _is_today(value: Any, now: datetime) -> bool:
    parsed = parse_iso(value)
    if isinstance(parsed, datetime):
        return parsed.astimezone(BERLIN).date() == now.astimezone(BERLIN).date()
    return False


def format_params(point: Point, lang: str, now: datetime) -> dict[str, str]:
    out: dict[str, str] = {}
    for k, v in point.params.items():
        if v in (None, "", [], {}):
            continue
        if isinstance(v, list):
            out[k] = "; ".join(str(x) for x in v)
            continue
        if k == "amount":
            out[k] = fmt_amount(v, lang)
            continue
        when = fmt_when(v, lang, now) if k in TIME_KEYS or isinstance(v, datetime) else None
        if when is not None:
            out[k] = when
            continue
        s = str(v)
        if k == "team":
            s = team_name(s, lang)
        if k == "kind" and point.key == "credential":
            s = CREDENTIAL_KIND.get(s, s.replace("_", " "))
        if lang == "de" and k in ("what", "topic", "label", "kind", "items", "owner"):
            translated = de_term(s, article=k == "owner")
            if translated == s and point.key == "apology" and _looks_english(s):
                continue  # "Das tut uns leid." rather than an English phrase in German
            s = translated
        out[k] = s
    if point.key == "equipment_out_of_order" and "item" in out:
        item = _strip_article(str(point.params["item"]))
        out["item"] = item
        de = de_term(item, article=True)
        out["item_de"] = de if de != item else f"Das Gerät „{item}“"
        out["item_de_lower"] = out["item_de"][0].lower() + out["item_de"][1:]
    if point.key == "planned_work":
        today = _is_today(point.params.get("until"), now)
        out["today"] = "today " if today else ""
        out["heute"] = "heute " if today else ""
    if point.key == "estimate_unconfirmed" and lang == "de" and "owner" in out:
        out["owner"] = re.sub(r"^die ", "der ", out["owner"])
    return out


def _fill(variants: list[str], params: dict[str, str]) -> str | None:
    for template in variants:
        if all(name in params for name in _PLACEHOLDER.findall(template)):
            text = template.format_map(params)
            text = re.sub(r"\s+", " ", text).strip()
            return text[:1].upper() + text[1:]
    return None


# ----------------------------------------------------------------------------- rendering


def _says_forbidden(text: str, must_not_say: list[str]) -> bool:
    low = text.lower()
    return any(p and p.strip().lower() in low for p in must_not_say)


def _lang(lang: str | None) -> str:
    short = (lang or "en")[:2].lower()
    return short if short in LANGUAGES else "en"


def render_point(point: Point, lang: str, now: datetime, must_not_say: list[str]) -> str:
    lang = _lang(lang)
    if point.key not in POINT_KEYS:
        return ""
    params = format_params(point, lang, now)
    hedged = point.fact_status != "confirmed" and point.key not in NON_FACT_KEYS
    if hedged and point.key in ("tip", "custom"):
        return ""  # an unconfirmed tip is left out, never hedged into a half-truth
    if hedged and point.key not in ("estimate_unconfirmed", "outside_suggestion"):
        variants = HEDGED.get(point.key, {}).get(lang)
        text = _fill(variants, params) if variants else None
        text = text or GENERIC_HEDGE[lang]
    else:
        text = _fill(PHRASES[point.key][lang], params) or ""
        if not text and point.text_en and lang == "en":
            text = point.text_en
    if text and _says_forbidden(text, must_not_say):
        if point.key in ("tip", "custom"):
            return ""
        text = GENERIC_HEDGE[lang]
    return text


def point_text_en(point: Point, now: datetime, must_not_say: list[str]) -> str:
    """What a point says in English: its own text, else the phrase table's.

    A model reading a bare key paraphrases it ("pending approval"); this gives it words.
    """
    return point.text_en or render_point(point, "en", now, must_not_say)


def greeting(brief: Brief, lang: str) -> str:
    with_name, without = GREETING.get(lang, GREETING["en"])
    return with_name.format(name=brief.first_name) if brief.first_name else without


def render(brief: Brief, lang: str, now: datetime) -> str:
    """The whole reply from the phrase table, in ``lang`` (English when not covered)."""
    lang = _lang(lang)
    body: list[str] = []
    tail: dict[str, list[str]] = {k: [] for k in TAIL_KEYS}
    for p in brief.points:
        s = render_point(p, lang, now, brief.must_not_say)
        if s:
            (tail[p.key] if p.key in tail else body).append(s)
    for pr in brief.promises:
        due = fmt_when(pr.due_at, lang, now)
        line = PROMISE[lang].format(text=pr.text.rstrip(". "), due=due)
        if not _says_forbidden(line, brief.must_not_say):
            body.append(line[:1].upper() + line[1:])
    if brief.next_update_at and not tail["next_update"]:
        at = Point(key="next_update", params={"at": brief.next_update_at.isoformat()})
        tail["next_update"].append(render_point(at, lang, now, brief.must_not_say))
    if not body and not any(tail.values()):
        body.append(_fill(PHRASES["ack"][lang], {}) or "")
    sentences = list(dict.fromkeys(body + tail["ask_if_solved"] + tail["next_update"]))
    return f"{greeting(brief, lang)}\n\n" + " ".join(s for s in sentences if s)
