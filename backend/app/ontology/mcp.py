"""Optional Read-Only MCP (JSON-RPC 2.0) endpoint mounted at ``/mcp``.

Exposes certified operational ontology tools without requiring an external MCP server:
  - ``get_system_ownership``
  - ``list_certified_predicates``
  - ``get_operational_edges``
  - ``list_disputed_items``
"""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Request

from app.api.deps import jsonable
from app.ontology import ground as ontology_ground
from app.ontology import store as ontology_store

mcp_router = APIRouter(tags=["mcp"])

TOOLS: list[dict[str, Any]] = [
    {
        "name": "get_system_ownership",
        "description": "Resolve certified system ownership for a unit via unit -> building -> property -> city inheritance.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "unit_id": {"type": "string"},
                "system_kind": {"type": "string", "default": "heating"},
            },
            "required": ["unit_id"],
        },
    },
    {
        "name": "list_certified_predicates",
        "description": "List all certified operational ontology predicates available to rules and snapshots.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "get_operational_edges",
        "description": "List certified operational edges (cascades, safety guardrails, trade/proof requirements).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "from_key": {"type": "string"},
                "relation": {"type": "string"},
            },
        },
    },
    {
        "name": "list_disputed_items",
        "description": "List all disputed ontology predicates, systems, and edges awaiting human certification.",
        "inputSchema": {"type": "object", "properties": {}},
    },
]


async def _call_tool(services: Any, name: str, args: dict[str, Any]) -> Any:
    async with services.db.tx() as tx:
        if name == "get_system_ownership":
            unit_id = str(args.get("unit_id") or "")
            system_kind = str(args.get("system_kind") or "heating")
            return await ontology_ground.system_owner(tx, unit_id, system_kind)
        if name == "list_certified_predicates":
            preds = await ontology_ground.certified_predicates(tx)
            return list(preds.values())
        if name == "get_operational_edges":
            return await ontology_ground.edges_for(
                tx,
                from_key=args.get("from_key"),
                relation=args.get("relation"),
                include_disputed=False,
            )
        if name == "list_disputed_items":
            return {
                "predicates": [
                    dict(r) for r in await ontology_store.list_predicates(tx, status="disputed")
                ],
                "systems": [
                    dict(r) for r in await ontology_store.list_systems(tx, status="disputed")
                ],
                "edges": [dict(r) for r in await ontology_store.list_edges(tx, status="disputed")],
            }
    raise KeyError(name)


@mcp_router.post("/mcp")
async def mcp_endpoint(request: Request) -> dict[str, Any]:
    try:
        payload = await request.json()
    except Exception:
        return {
            "jsonrpc": "2.0",
            "id": None,
            "error": {"code": -32700, "message": "Parse error: invalid JSON"},
        }
    if not isinstance(payload, dict):
        return {
            "jsonrpc": "2.0",
            "id": None,
            "error": {"code": -32600, "message": "Invalid Request: expected JSON object"},
        }
    req_id = payload.get("id")
    method = payload.get("method")
    params = payload.get("params")
    if params is None:
        params = {}
    elif not isinstance(params, dict):
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32602, "message": "Invalid params: expected JSON object"},
        }

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": "2024-11-05",
                "serverInfo": {"name": "arbio-operational-ontology", "version": "0.1.0"},
                "capabilities": {"tools": {}},
            },
        }
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}}
    if method == "tools/call":
        name = params.get("name")
        arguments = params.get("arguments")
        if arguments is None:
            arguments = {}
        elif not isinstance(arguments, dict):
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32602, "message": "Invalid arguments: expected JSON object"},
            }
        try:
            data = jsonable(await _call_tool(request.app.state.services, name, arguments))
        except KeyError:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32601, "message": f"Unknown tool {name!r}"},
            }
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "content": [{"type": "text", "text": json.dumps(data, default=str)}],
                "structuredContent": data,
            },
        }
    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }
