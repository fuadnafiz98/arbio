"""The brief a reply is written from.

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
    "repair_estimate_requested": ("who",),
    "leak_assessment_requested": (),
    "lock_report_received": (),
    "lock_review_pending": (),
    "work_report_received": (),
    "work_review_pending": (),
    "vendor_booked": ("who", "what", "when"),
    "vendor_completed": (),
    "repair_confirmation_pending": (),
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
    "repair_authorized": ("who",),
    "repair_work_reported": (),
    "ask_if_solved": (),
    "handover": ("team",),
    "clarify": ("question",),
    "access_change": ("what", "from"),
    "inventory_in_room": ("item", "location"),
    "inventory_pending_approval": ("item", "by"),
    "inventory_approved_pickup": ("item", "location"),
    "inventory_approved_delivery": ("item",),
    "inventory_declined": ("item", "reason"),
    "inventory_unavailable": ("item", "reason"),
    "inventory_restock": ("item", "by"),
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
            if p.text_en:
                out.append(p.text_en)  # values the brief states in its own words
        out += [p.due_at.isoformat() for p in self.promises]
        if self.next_update_at:
            out.append(self.next_update_at.isoformat())
        if self.first_name:
            out.append(self.first_name)
        return out


class TurnReply:
    """Staged reply accumulator across Phase A of a turn.

    Multiple work items (open needs) and ``say`` rules add lines here; Phase B sends
    one reply through the reply pipeline.
    """

    def __init__(self, *, reservation_id: str | None = None, language: str = "en"):
        self.reservation_id = reservation_id
        self.language = language
        self.kind: Literal["answer", "update", "ack", "question", "consent", "follow_up"] | None = (
            None
        )
        self.need_ids: list[int] = []
        self.points: list[Point] = []
        self.promises: list[BriefPromise] = []
        self.must_not_say: list[str] = []
        self.allowed_values: list[str] = []
        self.next_update_at: datetime | None = None
        self.sensitive: bool = False
        self.audience: Literal["guest", "property_manager", "building_management", "vendor"] = (
            "guest"
        )
        self.first_name: str | None = None

    @property
    def has_content(self) -> bool:
        return bool(self.points)

    def add_brief(self, brief: Brief) -> None:
        if brief.reservation_id and not self.reservation_id:
            self.reservation_id = brief.reservation_id
        if brief.first_name and not self.first_name:
            self.first_name = brief.first_name
        priority = {"ack": 0, "update": 1, "follow_up": 2, "answer": 3, "question": 4, "consent": 5}
        if self.kind is None or priority.get(brief.kind, 0) > priority.get(self.kind, 0):
            self.kind = brief.kind
        for nid in brief.need_ids:
            if nid not in self.need_ids:
                self.need_ids.append(nid)
        for p in brief.points:
            # Avoid duplicate identical points across work items.
            if not any(
                existing.key == p.key and existing.params == p.params for existing in self.points
            ):
                self.points.append(p)
        for pr in brief.promises:
            if not any(
                existing.text == pr.text and existing.due_at == pr.due_at
                for existing in self.promises
            ):
                self.promises.append(pr)
        for m in brief.must_not_say:
            if m not in self.must_not_say:
                self.must_not_say.append(m)
        for v in brief.allowed_values:
            if v not in self.allowed_values:
                self.allowed_values.append(v)
        if brief.next_update_at and (
            self.next_update_at is None or brief.next_update_at < self.next_update_at
        ):
            self.next_update_at = brief.next_update_at
        if brief.sensitive:
            self.sensitive = True

    def add_say_rule(self, rule_then: dict[str, Any], *, need_id: int | None = None) -> None:
        if rule_then.get("must_not_say"):
            phrase = str(rule_then["must_not_say"])
            if phrase not in self.must_not_say:
                self.must_not_say.append(phrase)
        if rule_then.get("must_say"):
            text = str(rule_then["must_say"])
            self.points.append(
                Point(key="custom", params={"text": text}, text_en=text, need_id=need_id)
            )
        if isinstance(rule_then.get("point"), dict):
            self.points.append(Point.model_validate(rule_then["point"]))
        if need_id is not None and need_id not in self.need_ids:
            self.need_ids.append(need_id)

    def build(self) -> Brief | None:
        if not self.points:
            return None
        return Brief(
            audience=self.audience,
            reservation_id=self.reservation_id,
            first_name=self.first_name,
            language=self.language,
            kind=self.kind or "answer",
            need_ids=list(self.need_ids),
            points=list(self.points),
            promises=list(self.promises),
            must_not_say=list(self.must_not_say),
            next_update_at=self.next_update_at,
            allowed_values=list(self.allowed_values),
            sensitive=self.sensitive,
        )
