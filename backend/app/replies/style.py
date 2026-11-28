"""Style guide and examples for guest replies. Data, editable without a deploy."""

import sqlalchemy as sa

from app.db.models import messages, style_examples
from app.db.session import Tx

STYLE_GUIDE = (
    "Write as Arbio's guest team. Short: two to five sentences. Answer what was asked first. "
    "Be specific: name the time, the person or team, and what happens next. Say plainly what is "
    "not known yet. Own Arbio's mistakes without blaming the guest. No internal terms (ticket, "
    "playbook, fault, vendor id). Mirror the guest's register; in German use the form of address "
    "the guest used. Never write a code: use the handle you were given. Never deny being automated."
)


async def seed_style_examples(tx: Tx) -> int:
    """Staff-written replies from the pack become the first examples."""
    rows = await tx.all(
        tx.select(messages, messages.c.sender_type == "staff", messages.c.direction == "out")
    )
    n = await tx.insert_many(
        style_examples,
        [
            {"language": "de" if _german(r["text"]) else "en", "text": r["text"], "source": "seed"}
            for r in rows
            if 20 < len(r["text"]) < 600
        ],
    )
    return n


def _german(text: str) -> bool:
    return any(w in f" {text.lower()} " for w in (" wir ", " ihre ", " sie ", " und ", " nicht "))


async def closest(tx: Tx, language: str, situation_type: str | None, limit: int = 2) -> list[str]:
    stmt = (
        tx.select(style_examples, style_examples.c.language == language)
        .order_by(
            (style_examples.c.situation_type == situation_type).desc().nulls_last(),
            sa.case((style_examples.c.source == "staff_edit", 0), else_=1),
            style_examples.c.id.desc(),
        )
        .limit(limit)
    )
    return [r["text"] for r in await tx.all(stmt)]
