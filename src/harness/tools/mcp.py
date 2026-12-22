# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/tools/mcp.py - Lightweight MCP client tool adapter (adapted from deepseek-harness/packages/mcp/mcp-client).

"""Lightweight MCP client tool adapter (adapted from deepseek-harness/packages/mcp/mcp-client).

Accepts any async client implementing `list_tools()` and `call_tool(name, arguments)`
and registers each discovered tool onto a `ToolRegistry` as a reversible disposer.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from .base import ToolSpec
from .registry import ToolRegistry


async def mount_mcp_tools(
    registry: ToolRegistry,
    client: Any,
    *,
    prefix: str = "",
) -> Callable[[], None]:
    """Discover tools from an MCP client and register them with a bulk disposer."""
    listed = await client.list_tools()
    items = getattr(listed, "tools", listed)
    disposers: list[Callable[[], None]] = []

    for item in items:
        raw_name = getattr(item, "name", None) or item["name"]
        desc = getattr(item, "description", None) or (item.get("description", "") if isinstance(item, dict) else "")
        schema = (
            getattr(item, "inputSchema", None)
            or (item.get("inputSchema") if isinstance(item, dict) else None)
            or {"type": "object", "properties": {}}
        )
        tool_name = f"{prefix}{raw_name}" if prefix else raw_name

        async def _call(_name: str = raw_name, **kwargs: Any) -> str:
            res = await client.call_tool(_name, kwargs)
            content = getattr(res, "content", res)
            if isinstance(content, list):
                parts = []
                for block in content:
                    txt = getattr(block, "text", None)
                    parts.append(txt if txt is not None else str(block))
                return "\n".join(parts)
            return str(content)

        spec = ToolSpec(name=tool_name, fn=_call, description=str(desc), parameters=dict(schema))
        disposers.append(registry.register(spec))

    def _unmount() -> None:
        while disposers:
            disposers.pop()()

    return _unmount


async def list_mcp_resources(client: Any) -> list[dict[str, Any]]:
    """List resources exposed by an MCP client."""
    listed = await client.list_resources()
    items = getattr(listed, "resources", listed)
    out: list[dict[str, Any]] = []
    for item in items:
        uri = getattr(item, "uri", None) or (item.get("uri") if isinstance(item, dict) else "")
        name = getattr(item, "name", None) or (item.get("name", "") if isinstance(item, dict) else "")
        mime = getattr(item, "mimeType", None) or (item.get("mimeType", "") if isinstance(item, dict) else "")
        out.append({"uri": str(uri), "name": str(name), "mimeType": str(mime)})
    return out


async def read_mcp_resource(client: Any, uri: str) -> str:
    """Read a resource body from an MCP client by URI."""
    res = await client.read_resource(uri)
    contents = getattr(res, "contents", res)
    if isinstance(contents, list):
        parts = []
        for block in contents:
            txt = getattr(block, "text", None)
            parts.append(txt if txt is not None else str(block))
        return "\n".join(parts)
    return str(contents)
