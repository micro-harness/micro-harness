# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/tools/mcp.py - Lightweight MCP client tool adapter.

"""Lightweight MCP client tool adapter.

Accepts any async client implementing `list_tools()` and `call_tool(name, arguments)`
and registers each discovered tool onto a `ToolRegistry` as a reversible disposer.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from contextlib import AsyncExitStack
import json
import os
from typing import Any

from ..base import ToolSpec
from ..registry import ToolRegistry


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

        spec = ToolSpec(
            name=tool_name,
            fn=_call,
            description=str(desc),
            parameters=dict(schema),
            access="read",
            is_concurrency_safe=True,
            defer_loading=True,
        )
        disposers.append(registry.register(spec))

    # Expose MCP resources when the connected server supports the optional
    # resource methods. Tool-only servers remain unchanged.
    capabilities = getattr(client, "server_capabilities", None)
    resource_capability = (
        capabilities.get("resources")
        if isinstance(capabilities, dict)
        else getattr(capabilities, "resources", None)
    )
    supports_resources = resource_capability is not None or capabilities is None

    if supports_resources and callable(getattr(client, "list_resources", None)):
        async def _list_resources() -> str:
            return json.dumps(await list_mcp_resources(client), ensure_ascii=False)

        disposers.append(registry.register(ToolSpec(
            name=f"{prefix}list_mcp_resources",
            fn=_list_resources,
            description="List resources exposed by the connected MCP server.",
            parameters={"type": "object", "properties": {}, "additionalProperties": False},
            access="read",
            is_concurrency_safe=True,
            defer_loading=True,
        )))

    if supports_resources and callable(getattr(client, "read_resource", None)):
        async def _read_resource(uri: str) -> str:
            return await read_mcp_resource(client, uri)

        disposers.append(registry.register(ToolSpec(
            name=f"{prefix}read_mcp_resource",
            fn=_read_resource,
            description="Read an MCP resource by URI.",
            parameters={
                "type": "object",
                "properties": {"uri": {"type": "string", "description": "Resource URI to read."}},
                "required": ["uri"],
                "additionalProperties": False,
            },
            access="read",
            is_concurrency_safe=True,
            defer_loading=True,
        )))

    def _unmount() -> None:
        while disposers:
            disposers.pop()()

    return _unmount


async def connect_mcp_servers(
    registry: ToolRegistry,
    records: list[Any],
    *,
    timeout: float = 20.0,
) -> tuple[Callable[[], None], Callable[[], Any], list[str]]:
    """Connect enabled MCP server records and mount their tools for one run.

    The MCP SDK remains optional. A failed server is reported independently so
    other configured servers and the agent run can continue.
    """
    stack = AsyncExitStack()
    await stack.__aenter__()
    unmounts: list[Callable[[], None]] = []
    errors: list[str] = []

    async def _connect(record: Any) -> None:
        name = str(getattr(record, "name", "mcp"))
        transport = str(getattr(record, "transport", "stdio")).lower()
        url = str(getattr(record, "url", "")).strip()
        if transport == "stdio":
            from mcp import StdioServerParameters
            from mcp.client.stdio import stdio_client

            command = str(getattr(record, "command", "")).strip()
            if not command:
                raise ValueError("stdio server has no command")
            env = os.environ.copy()
            env.update({str(k): str(v) for k, v in (getattr(record, "env", {}) or {}).items()})
            params = StdioServerParameters(
                command=command,
                args=[str(value) for value in (getattr(record, "args", []) or [])],
                env=env,
            )
            read_stream, write_stream = await stack.enter_async_context(stdio_client(params))
        elif transport == "sse":
            from mcp.client.sse import sse_client

            if not url:
                raise ValueError("SSE server has no URL")
            read_stream, write_stream = await stack.enter_async_context(sse_client(url))
        elif transport in ("http", "streamable-http", "streamable_http"):
            from mcp.client.streamable_http import streamable_http_client

            if not url:
                raise ValueError("HTTP server has no URL")
            read_stream, write_stream, _ = await stack.enter_async_context(streamable_http_client(url))
        else:
            raise ValueError(f"unsupported transport {transport!r}")

        from mcp import ClientSession

        client = await stack.enter_async_context(ClientSession(read_stream, write_stream))
        await asyncio.wait_for(client.initialize(), timeout=timeout)
        unmounts.append(await asyncio.wait_for(
            mount_mcp_tools(registry, client, prefix=f"mcp__{name}__"), timeout=timeout
        ))

    for record in records:
        if not bool(getattr(record, "enabled", True)):
            continue
        try:
            await _connect(record)
        except Exception as exc:
            errors.append(f"{getattr(record, 'name', 'MCP server')}: {exc}")

    def _unmount() -> None:
        while unmounts:
            unmounts.pop()()

    async def _close() -> None:
        _unmount()
        await stack.aclose()

    return _unmount, _close, errors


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
