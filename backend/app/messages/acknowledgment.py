"""Record a receipt for a new issue without marking the guest's question answered."""

from typing import Any

from app.cases.service import ensure_case, note_guest_message, stay_phase
from app.db.models import cases, messages, needs
from app.db.session import Row, Tx
from app.playbooks.store import bodies
from app.routing.split import (
    extract_observations,
    flags_of,
    is_followup,
    language_of,
    offline_split,
)

ACKNOWLEDGMENT = "intake_ack"
ISSUE_TYPES = {"something_broken", "dirty_flat", "building_outage"}
STAFF_OR_URGENT = {"danger", "health", "legal", "no_access", "nowhere_to_sleep"}
ACKNOWLEDGMENT_TEMPLATES = {
    "en": "Thanks for letting us know. I’m sorry for the trouble. I’m looking into it.",
    "de": "Danke für Ihre Nachricht. Es tut mir leid, dass Sie dieses Problem haben. Ich kümmere mich darum.",
    "fr": "Merci de nous avoir prévenus. Je suis désolé pour ce désagrément. Je regarde ce que je peux faire.",
    "it": "Grazie per avercelo segnalato. Mi dispiace per il disagio. Sto verificando cosa posso fare.",
    "es": "Gracias por avisarnos. Siento las molestias. Estoy revisando cómo podemos ayudarle.",
}


def counts_as_guest_reply(message: Row) -> bool:
    return (
        message["direction"] == "out"
        and message["sender_type"] in ("staff", "agent")
        and message.get("category") != ACKNOWLEDGMENT
    )


async def prepare_acknowledgment(
    tx: Tx, services: Any, stay: Row, text: str
) -> tuple[Row, str] | None:
    flags = flags_of(text)
    observations = extract_observations(text, flags)
    if (
        STAFF_OR_URGENT.intersection(flags)
        or is_followup(text.lower())
        or observations.get("guest.says_fixed") is True
        or observations.get("guest.asks_for_person") is True
    ):
        return None
    issue_types = ISSUE_TYPES.intersection(
        draft.situation_type for draft in offline_split(text, await bodies(tx))
    )
    if not issue_types:
        return None
    case, _ = await ensure_case(tx, services, reservation_id=stay["resource_id"])
    case = await tx.one(tx.select(cases, cases.c.id == case["id"]).with_for_update())
    if case["mode"] != "agent" or case["status"] != "open":
        return None
    if await tx.count(
        messages, messages.c.case_id == case["id"], messages.c.category == ACKNOWLEDGMENT
    ):
        return None
    if await tx.count(
        needs,
        needs.c.case_id == case["id"],
        needs.c.status == "open",
        needs.c.situation_type.in_(issue_types),
    ):
        return None
    now = services.now()
    case = await note_guest_message(tx, services, case, now, stay_phase(stay, now))
    language = language_of(text, default=(stay["language"] or "en").split("-")[0].lower())
    return case, language if language in ACKNOWLEDGMENT_TEMPLATES else "en"
