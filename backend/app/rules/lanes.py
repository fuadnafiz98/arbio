"""Lane selection per work item and step.

Code picks one of three lanes:
- ``Lane.RULE``        — a rule in the current step matches the snapshot
- ``Lane.CONSTRAINED`` — a playbook fits, but no rule matches (or the rule lane stalled)
- ``Lane.OPEN``        — no playbook fits, confidence is below threshold, or playbook_does_not_fit

Design note: the knowledge of what to do is incomplete at the start, and the lanes match
that. A step with a matching rule runs in code, a step with a playbook but no rule goes
to the model with that step's tools only, and everything else goes to the model with
its actions forced to ``ask``. Behaviour gets more predictable as rules are added; a
step with no rule yet still depends on the model's judgment.
"""

from enum import StrEnum
from typing import Any

from app.rules.evaluator import has_matching_action_rule
from app.rules.snapshot import FactSnapshot


class Lane(StrEnum):
    RULE = "rule"
    CONSTRAINED = "constrained"
    OPEN = "open"


def pick_lane(
    *,
    playbook_id: str | None,
    step_rules: list[dict[str, Any]],
    snap: FactSnapshot,
    set_aside: set[int] | None = None,
    step_turns: int = 0,
    confidence: float = 1.0,
    min_confidence: float = 0.6,
    marked_not_fit: bool = False,
) -> Lane:
    """Decide which lane runs this step of the work item."""
    if (
        not playbook_id
        or playbook_id == "default_unknown"
        or confidence < min_confidence
        or marked_not_fit
    ):
        return Lane.OPEN

    # Dropping a lane: not done after 3 turns in the rule lane,
    # or the guest says the fix did not work -> constrained lane.
    if step_turns >= 3 or snap.get("guest.says_fixed") is False:
        return Lane.CONSTRAINED

    if has_matching_action_rule(step_rules, snap, skip=set_aside):
        return Lane.RULE

    return Lane.CONSTRAINED
