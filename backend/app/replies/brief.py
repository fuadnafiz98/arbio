"""The brief a reply is written from (plan section 19).

``message_guest`` never sends the agent's raw text. It produces a brief: which needs to
answer, the points to make with the facts behind them and their status, promises with
clock times, what must not be said, and the language. The drafter writes from it; the
code checks compare the text against it.

Each point has a ``key`` from ``POINT_KEYS`` and ``params``. The offline drafter renders
keys from a phrase table; a model drafter reads ``text_en`` and the params.
"""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

FactStatus = Literal["confirmed", "conflicting", "claimed", "unknown"]

# key -> params it uses. Times are ISO strings with offset; amounts are numbers in EUR.
POINT_KEYS: dict[str, tuple[str, ...]] = {
    "ack": (),
    "apology": ("what",),
    "planned_work": ("what", "until", "source"),
    "estimate_unconfirmed": ("claimed", "owner"),
    "estimate_confirmed": ("what", "eta"),
    "fault_resolved": ("what",),
    "next_update": ("at",),
    "vendor_requested": ("who", "what"),
    "vendor_booked": ("who", "what", "when"),
    "cleaner_coming": ("when", "items"),
    "equipment_out_of_order": ("item", "note"),
    "outside_suggestion": ("name", "detail", "url"),
    "credential": ("kind", "handle", "location"),
    "entry_steps": ("steps",),
    "fact_answer": ("label", "value"),
    "unknown_finding_out": ("topic", "by"),
    "compensation_pending": ("by",),
    "compensation_granted": ("amount", "kind"),
    "consent_request": ("question",),
    "move_offer": ("unit_name", "from", "to", "note"),
    "move_done": ("unit_name", "from", "to"),
    "cancel_done": ("amount",),
    "person_coming": ("who", "eta"),
    "ask_if_solved": (),
    "handover": ("team",),
    "clarify": ("question",),
    "access_change": ("what", "from"),
    "tip": ("text",),
    "custom": ("text",),
}


class Point(BaseModel):
    key: str
    params: dict[str, Any] = {}
    text_en: str = ""
    need_id: int | None = None
    fact_status: FactStatus = "confirmed"
    source: str | None = None


class BriefPromise(BaseModel):
    text: str
    due_at: datetime


class Brief(BaseModel):
    audience: Literal["guest", "property_manager", "building_management", "vendor"] = "guest"
    reservation_id: str | None = None
    first_name: str | None = None
    language: str = "en"
    kind: Literal["answer", "update", "ack", "question", "consent", "follow_up"] = "answer"
    need_ids: list[int] = []
    points: list[Point] = Field(min_length=1)
    promises: list[BriefPromise] = []
    must_not_say: list[str] = []
    next_update_at: datetime | None = None
    # Values (times, dates, amounts, names, flat numbers) the text may contain.
    allowed_values: list[str] = []
    sensitive: bool = False

    def values(self) -> list[str]:
        """Every value the brief licenses the text to state."""
        out = list(self.allowed_values)
        for p in self.points:
            out += [str(v) for v in p.params.values() if v not in (None, "")]
        out += [p.due_at.isoformat() for p in self.promises]
        if self.next_update_at:
            out.append(self.next_update_at.isoformat())
        if self.first_name:
            out.append(self.first_name)
        return out
