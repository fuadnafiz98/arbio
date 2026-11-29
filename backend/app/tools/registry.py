"""The tool registry (plan section 10).

A tool is a name, a Pydantic argument model, a kind (``read`` or ``change``) and an
async function ``run(ctx, tx, args) -> dict``. Read tools run directly; changing tools
go through the gate. The registered set must equal the closed list in ``names.py``.

``permission`` builds the resource and context sent to the permission port for a
changing call; ``decision`` describes the decision ticket an ``ask`` turns into.
"""

import hashlib
import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, ValidationError

from app.db.session import Row, Tx
from app.tools.names import ALL_TOOLS, CHANGE_TOOLS, READ_TOOLS

RunFn = Callable[["ToolCtx", Tx, Any], Awaitable[dict[str, Any]]]
PermFn = Callable[["ToolCtx", Tx, Any], Awaitable[tuple[dict[str, Any], dict[str, Any]]]]
DecisionFn = Callable[["ToolCtx", Tx, Any, Any], Awaitable[dict[str, Any]]]


# Reads every constrained step may use: they answer what guests ask most often.
SAFE_READS = {
    "get_stay",
    "get_unit",
    "get_facts",
    "search_knowledge",
    "get_jobs",
    "find_availability",
}
# How a case turn answers its guest, whatever the step.
ANSWER_TOOLS = {"message_guest", "make_promise", "ask_clarifying_question"}


class ToolError(Exception):
    """Returned to the model as a tool result, so it can try another way (section 8)."""


@dataclass
class Tool:
    name: str
    kind: str  # read | change
    args: type[BaseModel]
    run: RunFn
    description: str
    group: str
    permission: PermFn | None = None
    decision: DecisionFn | None = None
    claims_nights: bool = False


@dataclass
class ToolCtx:
    """What a tool may know about the turn that calls it."""

    services: Any
    session: Row
    case: Row | None = None
    fault: Row | None = None
    event: Row | None = None
    need: Row | None = None
    mode: str = "agent"  # agent | assist
    force_ask: bool = False
    situation_type: str | None = None
    actor: dict[str, Any] = field(default_factory=dict)
    context_items: list[dict[str, Any]] = field(default_factory=list)
    resumed_ticket: Row | None = None
    turn_messages: list[int] = field(default_factory=list)
    lane: str | None = None
    rule_ids: list[int] = field(default_factory=list)
    snapshot: dict[str, Any] | None = None
    snapshot_hash: str | None = None
    staged_reply: Any = None
    intake_acknowledged: bool = False
    marked_not_fit: bool = False
    # The turn's reply was blocked or sent to staff: the guest has not heard it.
    reply_held: bool = False

    @property
    def session_id(self) -> int:
        return int(self.session["id"])

    @property
    def case_id(self) -> int | None:
        return int(self.case["id"]) if self.case else None

    @property
    def fault_id(self) -> int | None:
        return int(self.fault["id"]) if self.fault else None

    @property
    def reservation_id(self) -> str | None:
        return self.case["reservation_id"] if self.case else None

    def now(self):
        return self.services.now()

    def idem_key(self, tool: str, args: BaseModel) -> str:
        """Event id + tool + a hash of the arguments (section 8)."""
        body = json.dumps(args.model_dump(mode="json"), sort_keys=True, default=str)
        event_id = self.event["id"] if self.event else "none"
        digest = hashlib.sha256(f"{event_id}|{tool}|{body}".encode()).hexdigest()[:20]
        return f"s{self.session_id}:e{event_id}:{tool}:{digest}"


class Registry:
    def __init__(self) -> None:
        self.tools: dict[str, Tool] = {}

    def register(
        self,
        name: str,
        args: type[BaseModel],
        *,
        description: str,
        group: str,
        permission: PermFn | None = None,
        decision: DecisionFn | None = None,
        claims_nights: bool = False,
    ) -> Callable[[RunFn], RunFn]:
        if name not in ALL_TOOLS:
            raise ValueError(f"{name} is not in the closed tool list")
        kind = "read" if name in READ_TOOLS else "change"

        def deco(fn: RunFn) -> RunFn:
            self.tools[name] = Tool(
                name, kind, args, fn, description, group, permission, decision, claims_nights
            )
            return fn

        return deco

    def get(self, name: str) -> Tool:
        if name not in self.tools:
            raise ToolError(f"Unknown tool {name}")
        return self.tools[name]

    def validate(self, name: str, raw: dict[str, Any]) -> BaseModel:
        tool = self.get(name)
        try:
            return tool.args.model_validate(raw or {})
        except ValidationError as exc:
            problems = "; ".join(
                f"{'.'.join(map(str, e['loc']))}: {e['msg']}"
                for e in exc.errors(include_input=False)
            )
            raise ToolError(f"Invalid arguments for {name}: {problems}") from exc

    def for_session(
        self,
        mode: str = "agent",
        subject_type: str = "case",
        *,
        lane: str | None = None,
        step_tools: list[str] | None = None,
        forbidden: set[str] | None = None,
        last_step: bool = False,
    ) -> list[Tool]:
        """The tools one model call may use.

        In person mode the conversation is read-only. The constrained lane offers the
        step's tools, the safe reads and, in a case, the tools that answer the guest: a
        step must never be a dead end where the model can neither look nor reply. The
        last step of a turn offers no reads, so the call acts or replies.
        """
        tools = list(self.tools.values())
        guest_facing = {"message_guest", "ask_clarifying_question", "send_credential"}
        if mode == "assist":
            tools = [t for t in tools if t.name not in guest_facing]
        if lane == "constrained" and step_tools is not None:
            allowed = set(step_tools) | SAFE_READS | {"finish_turn", "playbook_does_not_fit"}
            if subject_type == "case":
                allowed |= ANSWER_TOOLS
            tools = [t for t in tools if t.name in allowed]
        if last_step:
            tools = [t for t in tools if t.kind != "read" and t.name != "playbook_does_not_fit"]
            if subject_type == "case" and mode != "assist":
                names = {t.name for t in tools}
                tools += [self.tools[n] for n in sorted(ANSWER_TOOLS - names) if n in self.tools]
        if forbidden:
            tools = [t for t in tools if t.name not in forbidden]
        return tools

    def missing(self) -> set[str]:
        return set(ALL_TOOLS) - set(self.tools)


registry = Registry()


def load_all() -> Registry:
    """Import every tool module so each registers itself."""
    from app.tools import (  # noqa: F401
        climate,
        devices,
        guest,
        inventory,
        knowledge,
        money,
        playbook,
        promises,
        reads,
        resources,
        scheduling,
        stays,
        work,
    )

    return registry


__all__ = [
    "CHANGE_TOOLS",
    "READ_TOOLS",
    "Registry",
    "Tool",
    "ToolCtx",
    "ToolError",
    "registry",
    "load_all",
]
