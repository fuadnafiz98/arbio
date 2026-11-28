"""Filled templates per language for the three templated message kinds (plan section 19).

1. Safety message with the local emergency number (112)
2. Credential delivery (using handles only, never real codes)
3. First holding reply with a clock time in the property's local timezone
"""

from datetime import datetime
from typing import Any

from app.timeutil import DEFAULT_TZ, to_local

SAFETY_TEMPLATES: dict[str, str] = {
    "en": "If anyone is in danger, call the emergency number {number} now. A colleague is taking over your message right away.",
    "de": "Wenn jemand in Gefahr ist, rufen Sie bitte sofort den Notruf {number}. Eine Kollegin oder ein Kollege übernimmt Ihre Nachricht sofort.",
    "fr": "Si quelqu'un est en danger, appelez immédiatement le {number}. Un collègue prend le relais tout de suite.",
    "it": "Se qualcuno è in pericolo, chiami subito il numero di emergenza {number}. Un collega sta prendendo in carico il suo messaggio immediatamente.",
    "es": "Si alguien está en peligro, llame de inmediato al {number}. Un compañero se hace cargo de su mensaje ahora mismo.",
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


def render_safety(language: str = "en", *, emergency_number: str = "112") -> str:
    return SAFETY_TEMPLATES[_lang(language)].format(number=emergency_number)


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
