# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/tools/MCPTool/resources.py - MCP resource listing and reading ToolSpecs.

"""Deferred MCP resource tools (`list_mcp_resources`, `read_mcp_resource`)."""

from __future__ import annotations

import json
from typing import Any

from ..base import ToolSpec


def make_mcp_resource_tools(mcp_clients: list[Any] | None = None) -> tuple[ToolSpec, ...]:
    async def list_mcp_resources(server: str = "") -> str:
        """List resources exposed by connected MCP servers."""
        out: list[dict[str, Any]] = []
        for cl in mcp_clients or []:
            sname = getattr(cl, "name", "mcp")
            if server and sname != server:
                continue
            list_fn = getattr(cl, "list_resources", None)
            if callable(list_fn):
                try:
                    res = await list_fn()
                    out.extend(res or [])
                except Exception as exc:
                    out.append({"server": sname, "error": str(exc)})
        return json.dumps({"resources": out})

    async def read_mcp_resource(server: str, uri: str) -> str:
        """Read a specific resource URI from a connected MCP server."""
        for cl in mcp_clients or []:
            if getattr(cl, "name", "") == server:
                read_fn = getattr(cl, "read_resource", None)
                if callable(read_fn):
                    res = await read_fn(uri)
                    return json.dumps({"server": server, "uri": uri, "content": res})
        return json.dumps({"error": f"MCP server {server!r} not connected or does not support read_resource."})

    return (
        ToolSpec(
            name="list_mcp_resources",
            fn=list_mcp_resources,
            description="List available resources from connected MCP servers.",
            parameters={"type": "object", "properties": {"server": {"type": "string"}}, "required": []},
            access="read",
            defer_loading=True,
        ),
        ToolSpec(
            name="read_mcp_resource",
            fn=read_mcp_resource,
            description="Read a specific resource URI from a connected MCP server.",
            parameters={
                "type": "object",
                "properties": {"server": {"type": "string"}, "uri": {"type": "string"}},
                "required": ["server", "uri"],
            },
            access="read",
            defer_loading=True,
        ),
    )
