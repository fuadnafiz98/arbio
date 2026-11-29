"""Filled templates per language for the three templated message kinds (plan section 19).

1. Safety message with the local emergency number (112), worded per kind of danger
2. Credential delivery (using handles only, never real codes)
3. First holding reply with a clock time in the property's local timezone
"""

from datetime import datetime
from typing import Any

from app.timeutil import DEFAULT_TZ, to_local

SAFETY_TEMPLATES: dict[str, str] = {
    "en": "If anyone is in danger, call the emergency number {number} now. We have marked your report as urgent.",
    "de": "Wenn jemand in Gefahr ist, rufen Sie sofort den Notruf {number}. Wir haben Ihre Meldung als dringend markiert.",
    "fr": "Si quelqu'un est en danger, appelez immédiatement le {number}. Nous avons marqué votre signalement comme urgent.",
    "it": "Se qualcuno è in pericolo, chiami subito il numero di emergenza {number}. Abbiamo segnalato la sua richiesta come urgente.",
    "es": "Si alguien está en peligro, llame de inmediato al {number}. Hemos marcado su aviso como urgente.",
}

# The danger text names the right first steps for the kind of danger; every kind ends
# with the urgency line. A kind missing in a language falls back to generic.
_TAKEOVER = {
    "en": "We have marked your report as urgent.",
    "de": "Wir haben Ihre Meldung als dringend markiert.",
}

SAFETY_BY_KIND: dict[str, dict[str, str]] = {
    "generic": SAFETY_TEMPLATES,
    "gas": {
        "en": "If you smell gas: do not use light switches, electrical devices or open flames. Open the windows, leave the flat with everyone and call the emergency number {number} from outside.",
        "de": "Bei Gasgeruch: Bitte keine Lichtschalter, elektrischen Geräte oder offenes Feuer benutzen. Öffnen Sie die Fenster, verlassen Sie mit allen die Wohnung und rufen Sie von draußen den Notruf {number}.",
    },
    "fire": {
        "en": "If there is fire or smoke: leave the flat with everyone now, close the doors behind you, do not use the lift and call the emergency number {number} from outside.",
        "de": "Bei Feuer oder Rauch: Verlassen Sie sofort mit allen die Wohnung, schließen Sie die Türen hinter sich, benutzen Sie nicht den Aufzug und rufen Sie von draußen den Notruf {number}.",
    },
    "water_electric": {
        "en": "If water is near lights, sockets or electrical devices: do not touch them or any switches and keep away from the wet area. If anyone is in danger, call the emergency number {number} now.",
        "de": "Wenn Wasser in der Nähe von Lampen, Steckdosen oder elektrischen Geräten ist: Bitte diese und alle Schalter nicht berühren und Abstand halten. Wenn jemand in Gefahr ist, rufen Sie sofort den Notruf {number}.",
    },
    "person": {
        "en": "If someone is locked in, hurt or unwell, call the emergency number {number} now and stay with them.",
        "de": "Wenn jemand eingeschlossen, verletzt oder krank ist, rufen Sie sofort den Notruf {number} und bleiben Sie bei der Person.",
    },
}
# Sent at once when a guest reports a health concern and a person takes over.
HEALTH_HANDOVER_TEMPLATES: dict[str, str] = {
    "en": "Thank you for telling us. A colleague from our guest team is taking this over personally and will write to you by {time} at the latest. If anyone needs urgent medical help, call 112.",
    "de": "Danke, dass Sie uns das mitteilen. Eine Kollegin oder ein Kollege aus unserem Gästeteam übernimmt das persönlich und meldet sich spätestens um {time} Uhr bei Ihnen. Wenn jemand dringend medizinische Hilfe braucht, rufen Sie bitte den Notruf 112.",
}

CREDENTIAL_TEMPLATES: dict[str, str] = {
    "en": "Here is your {kind}: {handle}.{loc} Please let us know once it works.",
    "de": "Hier ist Ihr {kind}: {handle}.{loc} Bitte geben Sie uns kurz Bescheid, ob es funktioniert.",
    "fr": "Voici votre {kind} : {handle}.{loc} Merci de nous confirmer que cela fonctionne.",
    "it": "Ecco il suo {kind}: {handle}.{loc} Ci faccia sapere se funziona.",
    "es": "Aquí tiene su {kind}: {handle}.{loc} Por favor, avísenos cuando funcione.",
}

HOLDING_TEMPLATES: dict[str, str] = {
    "en": "Thank you for your message. We are looking into this right now and will update you by {time} at the latest.",
    "de": "Vielen Dank für Ihre Nachricht. Wir kümmern uns gerade darum und melden uns spätestens um {time} Uhr bei Ihnen.",
    "fr": "Merci pour votre message. Nous vérifions cela tout de suite et reviendrons vers vous au plus tard à {time}.",
    "it": "Grazie per il suo messaggio. Stiamo verificando subito e la aggiorneremo al più tardi entro le {time}.",
    "es": "Gracias por su mensaje. Lo estamos revisando ahora mismo y le actualizaremos a más tardar a las {time}.",
}


def _lang(language: str | None) -> str:
    code = (language or "en").split("-")[0].lower()
    return code if code in SAFETY_TEMPLATES else "en"


def render_safety(
    language: str = "en", *, kind: str = "generic", emergency_number: str = "112"
) -> str:
    lang = _lang(language)
    text = (SAFETY_BY_KIND.get(kind) or {}).get(lang)
    if kind == "generic" or text is None:
        return SAFETY_TEMPLATES[lang].format(number=emergency_number)
    return f"{text} {_TAKEOVER[lang]}".format(number=emergency_number)


def render_health_handover(
    language: str | None, *, reply_by: datetime, tz_name: str = DEFAULT_TZ
) -> str:
    local_time = to_local(reply_by, tz_name).strftime("%H:%M")
    text = HEALTH_HANDOVER_TEMPLATES.get(_lang(language), HEALTH_HANDOVER_TEMPLATES["en"])
    return text.format(time=local_time)


def render_credential(
    language: str,
    *,
    kind: str,
    handle: str,
    location: str | None = None,
) -> str:
    loc = f" ({location})" if location else ""
    return CREDENTIAL_TEMPLATES[_lang(language)].format(
        kind=kind.replace("_", " "), handle=handle, loc=loc
    )


def render_holding(
    language: str,
    *,
    next_update_at: datetime,
    tz_name: str = DEFAULT_TZ,
) -> str:
    local_time = to_local(next_update_at, tz_name).strftime("%H:%M")
    return HOLDING_TEMPLATES[_lang(language)].format(time=local_time)


def maybe_template(
    brief_kind: str,
    points: list[Any],
    *,
    language: str,
    next_update_at: datetime | None,
    tz_name: str = DEFAULT_TZ,
) -> str | None:
    """Return a filled template if the brief is purely one of the three templated kinds."""
    if brief_kind == "ack" and next_update_at and len(points) <= 3:
        keys = {getattr(p, "key", "") for p in points}
        if keys <= {"ack", "handover", "next_update"}:
            return render_holding(language, next_update_at=next_update_at, tz_name=tz_name)
    if len(points) in (1, 2):
        cred = next((p for p in points if getattr(p, "key", "") == "credential"), None)
        others = [p for p in points if p is not cred]
        if (
            cred
            and getattr(cred, "fact_status", "confirmed") == "confirmed"
            and all(getattr(p, "key", "") == "ask_if_solved" for p in others)
        ):
            return render_credential(
                language,
                kind=str(cred.params.get("kind") or "code"),
                handle=str(cred.params.get("handle") or ""),
                location=cred.params.get("location"),
            )
    return None
