"""Provider-neutral prompt and output shapes."""

from dataclasses import dataclass, field
from typing import Any


@dataclass
class ToolCall:
    name: str
    args: dict[str, Any]
    id: str = ""


@dataclass
class Turn:
    """One entry of a prompt's conversation."""

    role: str  # user | model | tool
    text: str | None = None
    tool_calls: list[ToolCall] = field(default_factory=list)
    tool_name: str | None = None
    tool_result: Any = None
    images: list[tuple[bytes, str]] = field(default_factory=list)
    provider_content: dict[str, Any] | None = None
    tool_call_id: str | None = None


@dataclass
class Prompt:
    system: str
    turns: list[Turn]

    def key_material(self) -> dict[str, Any]:
        return {
            "system": self.system,
            "turns": [
                {
                    "role": t.role,
                    "text": t.text,
                    "calls": [(c.name, c.args) for c in t.tool_calls],
                    "tool": t.tool_name,
                    "result": t.tool_result,
                }
                for t in self.turns
            ],
        }


@dataclass
class ModelOutput:
    text: str | None
    tool_calls: list[ToolCall]
    model: str
    tier: int
    tokens_in: int = 0
    tokens_out: int = 0
    raw: dict[str, Any] = field(default_factory=dict)
    cached: bool = False
    offline: bool = False
    data: Any = None  # parsed structured output, when a schema was given


class ModelUnavailable(Exception):
    pass
