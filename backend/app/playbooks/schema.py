"""One Pydantic model validates seed files, proposed versions and ``body jsonb``.

Every entry in ``gather`` and ``tools`` must be a known tool; every ``needs`` and
``proof`` term must be in the lists below. There is no expression language.
"""

import re
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.tools.names import ALL_TOOLS, READ_TOOLS

PROOF_TERMS = (
    "lock_opened",
    "device_reading",
    "photo",
    "staff_note",
    "vendor_done_proven",
    "guest_confirms",
    "payout_sent",
    "stay_changed",
)
_NEEDS = [
    r"guest_verified",
    r"guest_consent:(entry|move|cancel)",
    r"fact_confirmed:[a-z_:]+",
    r"hold_placed",
    r"decision:(money|move|vendor_cost)",
    r"owner_consent",
    r"flat_empty",
]
NEEDS_RE = re.compile("^(" + "|".join(_NEEDS) + ")$")


class Step(BaseModel):
    id: str | None = None
    goal: str
    tools: list[str]
    why: str
    needs: list[str] = []
    # Optional words that tell the offline policy this step applies to the message.
    when: list[str] = []

    def step_id(self, index: int = 0) -> str:
        if self.id:
            return self.id
        slug = re.sub(r"[^a-z0-9]+", "_", self.goal.lower()).strip("_")[:40]
        return slug or f"step_{index}"


class Proof(BaseModel):
    any_of: list[str] | None = None
    all_of: list[str] | None = None

    @model_validator(mode="after")
    def one_form(self) -> "Proof":
        if bool(self.any_of) == bool(self.all_of):
            raise ValueError("proof is {any_of: [...]} or {all_of: [...]}")
        return self

    def terms(self) -> list[str]:
        return self.any_of or self.all_of or []

    def satisfied(self, seen: set[str]) -> bool:
        if self.any_of:
            return bool(seen & set(self.any_of))
        return set(self.all_of or []) <= seen


class PlaybookTrigger(BaseModel):
    event: Literal["stay.before_arrival", "stay.after_departure", "stay.times_changed"]
    lead_hours: float | None = Field(default=None, ge=0, le=72)
    delay_minutes: int = Field(default=15, ge=0, le=360)
    check_tool: str | None = None


class PlaybookBody(BaseModel):
    id: str = Field(pattern=r"^[a-z][a-z0-9_]+$")
    title: str
    scope: Literal["reservation", "unit", "building", "property"]
    owner_team: str
    situation_types: list[str] = []
    urgency: Literal["urgent", "high", "normal", "low"] = "normal"
    signals: list[str] = []
    triggers: list[PlaybookTrigger] = []
    observations: dict[str, list[str | bool | int]] = {}
    guidance: str = ""
    gather: list[str] = []
    steps: list[Step]
    never: list[str] = []
    update_guest_every_minutes: int | None = None
    trade: str | None = None
    proof: Proof

    def effective_situation_types(self) -> list[str]:
        return list(dict.fromkeys([self.id, *self.situation_types]))

    @field_validator("signals")
    @classmethod
    def lower(cls, v: list[str]) -> list[str]:
        return [s.lower() for s in v]


def validate_body(body: dict) -> tuple[PlaybookBody | None, list[str]]:
    """Every failure, not just the first (used by the API's 422)."""
    errors: list[str] = []
    try:
        pb = PlaybookBody.model_validate(body)
    except ValueError as exc:
        return None, [str(exc)]
    for tool in pb.gather:
        if tool not in ALL_TOOLS:
            errors.append(f"gather: unknown tool {tool}")
    for i, step in enumerate(pb.steps):
        for tool in step.tools:
            if tool not in ALL_TOOLS:
                errors.append(f"steps[{i}].tools: unknown tool {tool}")
        for need in step.needs:
            if not NEEDS_RE.match(need):
                errors.append(f"steps[{i}].needs: unknown term {need}")
    for term in pb.proof.terms():
        if term not in PROOF_TERMS:
            errors.append(f"proof: unknown term {term}")
    for i, trig in enumerate(pb.triggers):
        if trig.check_tool and trig.check_tool not in READ_TOOLS:
            errors.append(f"triggers[{i}].check_tool: unknown read tool {trig.check_tool}")
    return (pb if not errors else None), errors
