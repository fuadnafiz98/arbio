from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Protocol


@dataclass(frozen=True)
class McpToolDescriptor:
    """Descriptor for an external ``baton.*`` tool exposed over MCP."""

    name: str
    description: str
    audience: Literal["staff", "internal"] = "staff"
    input_schema: dict[str, Any] = field(default_factory=dict)
    read_only: bool = True


class McpServerPort(Protocol):
    """Milestone 2/3 port for Baton MCP server exposing ``baton.*`` tools to external agents."""

    def list_tools(self) -> list[McpToolDescriptor]: ...

    async def invoke_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]: ...


DEFAULT_MCP_TOOLS: tuple[McpToolDescriptor, ...] = (
    McpToolDescriptor(
        name="baton.resolve_unit_context",
        description="Resolve 4-layer inherited context (city -> property -> building -> unit) for a unit.",
        read_only=True,
    ),
    McpToolDescriptor(
        name="baton.run_quick_sweep",
        description="Run deterministic sweep for low-battery locks, reused keybox hashes, and booking overlaps.",
        read_only=True,
    ),
    McpToolDescriptor(
        name="baton.get_case_file",
        description="Render scrubbed immutable Case File for a reservation/case.",
        read_only=True,
    ),
)


class StubMcpServer:
    """Milestone 2/3 MCP tool registry stub."""

    def list_tools(self) -> list[McpToolDescriptor]:
        return list(DEFAULT_MCP_TOOLS)

    async def invoke_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        return {"ok": False, "error": f"MCP tool '{name}' not yet wired in Milestone 1", "arguments": arguments}


__all__ = [
    "DEFAULT_MCP_TOOLS",
    "McpServerPort",
    "McpToolDescriptor",
    "StubMcpServer",
]
