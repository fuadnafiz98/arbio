"""The critic: a separate call that scores a draft on the rubric (plan section 19).

It sees the draft, the guest's language and what the reply must cover, not the brief's
reasoning. Below 0.6 the pipeline asks for one rewrite. Offline, the rubric is scored
in code.
"""

import json
import re
from typing import Any

from pydantic import BaseModel, Field

from app.llm.types import ModelOutput, Prompt, Turn
from app.replies.brief import Brief
from app.replies.checks import parse_times
from app.replies.phrases import point_text_en

BAR = 0.6
RUBRIC = (
    "Score this reply to a guest from 0 to 1. Rubric: answers what was asked; specific rather "
    "than generic; honest about what is not known; owns Arbio's mistakes without blaming the "
    "guest; gives the next step and its time; no internal terms; the register mirrors the "
    "guest's (formal or informal address in German, for example). Return JSON: score and "
    "notes (short, one per problem)."
)
INTERNAL_RE = re.compile(
    r"\b(ticket|playbook|(?<!our )(?<!my )fault|vendor|need_id|case id|escalat\w*|"
    r"tier \d|pipeline|goal key)\b",
    re.I,
)
GENERIC_RE = re.compile(
    r"(sorry for any inconvenience|thank you for your patience|we apologi[sz]e for the "
    r"inconvenience|we appreciate your understanding|entschuldigen sie die unannehmlichkeiten)",
    re.I,
)
BLAME_RE = re.compile(r"\b(you should have|your fault|you did not|you didn't|you failed)\b", re.I)


class CriticOut(BaseModel):
    score: float = Field(ge=0, le=1)
    notes: list[str] = []


def offline_score(text: str, brief: Brief, checks: list[dict[str, Any]]) -> CriticOut:
    score, notes = 1.0, []
    failed = {c["name"] for c in checks if not c["passed"]}
    if "needs_answered" in failed:
        score -= 0.3
        notes.append("does not answer every need")
    wants_time = bool(brief.next_update_at or brief.promises)
    if wants_time and not parse_times(text):
        score -= 0.2
        notes.append("no clock time for the next step")
    if INTERNAL_RE.search(text):
        score -= 0.3
        notes.append("uses an internal term")
    if GENERIC_RE.search(text):
        score -= 0.1
        notes.append("generic phrase")
    if BLAME_RE.search(text):
        score -= 0.3
        notes.append("blames the guest")
    unparsed = sum(c.get("unparsed", 0) for c in checks if c["name"] == "values_in_brief")
    if unparsed:
        score -= min(0.15, 0.05 * unparsed)
        notes.append(f"{unparsed} value(s) could not be checked")
    if len(text) > 600:
        score -= 0.1
        notes.append("long")
    if "no_vague_time" in failed:
        score -= 0.2
        notes.append("vague time")
    return CriticOut(score=round(max(0.0, min(1.0, score)), 2), notes=notes)


async def critique(
    services: Any,
    text: str,
    brief: Brief,
    checks: list[dict[str, Any]],
    *,
    case_id: int | None = None,
    session_id: int | None = None,
) -> dict[str, Any]:
    async def offline() -> ModelOutput:
        data = offline_score(text, brief, checks)
        return ModelOutput(
            text=data.model_dump_json(), tool_calls=[], model="offline-rubric", tier=0, data=data
        )

    now = services.now()
    covers = [point_text_en(p, now, brief.must_not_say) or p.key for p in brief.points]
    turn = {"language": brief.language, "the_reply_must_cover": covers, "reply": text}
    prompt = Prompt(
        system=RUBRIC, turns=[Turn(role="user", text=json.dumps(turn, ensure_ascii=False))]
    )
    out = await services.llm.ask(
        1,
        prompt,
        schema=CriticOut,
        offline=offline,
        session_id=session_id or 0,
        case_id=case_id or 0,
        purpose="reply_critic",
    )
    data = out.data
    if data is None:
        try:
            data = CriticOut.model_validate(json.loads(out.text or "{}"))
        except ValueError:
            data = offline_score(text, brief, checks)
    return {"score": float(data.score), "notes": list(data.notes), "offline": out.offline}
