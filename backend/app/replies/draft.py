"""Write a reply from its brief (plan section 19, stage "Draft").

A model writes directly in the guest's language, using the style guide and the closest
``style_examples``: the first draft on ``LLM_REPLY_DRAFT_TIER`` (tier 1 by default), a
rewrite on tier 2. With no model configured, the phrase table renders the brief
(``phrases.render``); a rewrite then drops the sentences a check objected to.
"""

import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from pydantic import BaseModel

from app.db.session import Tx
from app.llm.types import ModelOutput, Prompt, Turn
from app.replies import phrases
from app.replies.brief import Brief
from app.replies.checks import _PROMISE_RE, sentence_ok, sentences
from app.replies.style import STYLE_GUIDE, closest
from app.timeutil import DEFAULT_TZ, to_local

RULES = (
    "Rules: write one message in the language given, for the guest. State only what the "
    "brief's points say. A point whose fact_status is not 'confirmed' must be hedged in the "
    "same sentence ('according to …', 'we are checking …', 'not confirmed yet'), never stated "
    "as true, and never answered with 'Of course'. Never write anything listed in "
    "must_not_say. Use only the times, dates, amounts and names in the brief; write times as "
    "HH:MM (German: 'HH:MM Uhr'). Never write 'soon', 'shortly' or 'in a moment' without a "
    "clock time. The next update is next_update_at: use only that time in the closing "
    "sentence. Copy any {{cred:…}} handle exactly as given and never write a code. No "
    "internal words (ticket, playbook, fault, vendor, case). End with the next step and its "
    "time. Return JSON: text (the message) and translation_en (the same message in English)."
)


class DraftOut(BaseModel):
    text: str
    translation_en: str = ""


@dataclass
class Draft:
    text: str
    translation_en: str
    offline: bool
    model: str | None = None


def brief_for_model(brief: Brief, now: datetime, *, tz_name: str = DEFAULT_TZ) -> dict[str, Any]:
    """The brief as the model reads it, with times already in the guest's local form."""
    lang = brief.language if brief.language in phrases.LANGUAGES else "en"
    return {
        "language": brief.language,
        "audience": brief.audience,
        "first_name": brief.first_name,
        "kind": brief.kind,
        "now": to_local(now, tz_name).strftime("%A %d %B %Y %H:%M"),
        "points": [
            {
                "key": p.key,
                "text_en": phrases.point_text_en(p, now, brief.must_not_say),
                "params": phrases.format_params(p, lang, now),
                "fact_status": p.fact_status,
                "source": p.source,
            }
            for p in brief.points
        ],
        "promises": [
            # The due time is given once, in "due"; a clock time inside the text could clash.
            {
                "text": _PROMISE_RE.sub("", p.text).strip(),
                "due": phrases.fmt_when(p.due_at, lang, now),
            }
            for p in brief.promises
        ],
        "next_update_at": phrases.fmt_when(brief.next_update_at, lang, now)
        if brief.next_update_at
        else None,
        "must_not_say": brief.must_not_say,
    }


def repair(text: str, brief: Brief) -> str:
    """The offline rewrite: drop sentences a check objected to, keep the greeting."""
    head, sep, body = text.partition("\n\n")
    if not sep:
        head, body = "", text
    kept = [s for s in sentences(body) if sentence_ok(s, brief)]
    if not kept:
        kept = [phrases.PHRASES["ack"].get(brief.language, phrases.PHRASES["ack"]["en"])[0]]
    return (f"{head}\n\n" if head else "") + " ".join(kept)


async def write(
    tx: Tx,
    services: Any,
    brief: Brief,
    *,
    case_id: int | None = None,
    session_id: int | None = None,
    previous_texts: list[str] | None = None,
    feedback: list[str] | None = None,
    previous: "Draft | None" = None,
    situation_type: str | None = None,
    tz_name: str = DEFAULT_TZ,
) -> Draft:
    from app.replies.templates import maybe_template

    now = services.now()

    # Plan section 19: credential deliveries and first holding replies are always filled
    # templates per language, not LLM-drafted text (even when a live model is enabled).
    if previous is None:
        tmpl = maybe_template(
            brief.kind,
            brief.points,
            language=brief.language,
            next_update_at=brief.next_update_at,
            tz_name=tz_name,
        )
        if tmpl:
            en = (
                maybe_template(
                    brief.kind,
                    brief.points,
                    language="en",
                    next_update_at=brief.next_update_at,
                    tz_name=tz_name,
                )
                or tmpl
                if brief.language != "en"
                else tmpl
            )
            return Draft(text=tmpl, translation_en=en, offline=True, model="template")

    async def offline() -> ModelOutput:
        if previous is not None:
            text = repair(previous.text, brief)
            en = repair(previous.translation_en, brief) if brief.language != "en" else text
        else:
            text = phrases.render(brief, brief.language, now)
            en = phrases.render(brief, "en", now) if brief.language != "en" else text
        data = DraftOut(text=text, translation_en=en)
        return ModelOutput(
            text=data.model_dump_json(), tool_calls=[], model="offline-phrases", tier=0, data=data
        )

    # The first draft comes from the small, fast tier: the brief already holds every
    # fact and the code checks guard the result. A rewrite after failed checks uses tier 2.
    tier = 2 if previous is not None else int(getattr(services.settings, "llm_reply_draft_tier", 2))
    examples = (
        await closest(tx, brief.language, situation_type) if services.llm.tiers_from(tier) else []
    )
    turn: dict[str, Any] = {"brief": brief_for_model(brief, now, tz_name=tz_name)}
    if examples:
        turn["style_examples"] = examples
    if previous_texts:
        turn["earlier_messages_to_this_guest"] = previous_texts[-3:]
    if previous is not None:
        turn["your_previous_draft"] = previous.text
        turn["fix_this"] = feedback or []
    prompt = Prompt(
        system=f"{STYLE_GUIDE}\n\n{RULES}",
        turns=[Turn(role="user", text=json.dumps(turn, ensure_ascii=False, default=str))],
    )
    out = await services.llm.ask(
        tier,
        prompt,
        schema=DraftOut,
        offline=offline,
        session_id=session_id or 0,
        case_id=case_id or 0,
        purpose="reply_rewrite" if previous is not None else "reply_draft",
    )
    data = out.data
    if data is None:
        try:
            data = DraftOut.model_validate(json.loads(out.text or "{}"))
        except ValueError:
            data = (await offline()).data
    text = data.text.strip()
    en = (data.translation_en or "").strip() or (text if brief.language == "en" else "")
    return Draft(text=text, translation_en=en, offline=out.offline, model=out.model)
