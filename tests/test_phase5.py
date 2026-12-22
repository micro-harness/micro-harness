# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: tests/test_phase5.py - Tests/benchmark module (tests/test_phase5.py).

from __future__ import annotations

import pytest

from harness.providers.catalog import get_provider
from harness.providers.transports import (
    AnthropicMessagesTransport,
    GoogleGenAITransport,
    OpenAICompatTransport,
    create_transport,
)
from harness.tools.mcp import mount_mcp_tools
from harness.tools.registry import ToolRegistry


def test_transport_routing_and_anthropic_auth() -> None:
    anth = get_provider("anthropic")
    assert anth is not None
    t_api = create_transport(anth, "claude-sonnet-4", api_key="sk-ant-api03-test")
    assert isinstance(t_api, AnthropicMessagesTransport)
    assert t_api._headers()["x-api-key"] == "sk-ant-api03-test"

    t_oauth = create_transport(anth, "claude-sonnet-4", api_key="sk-ant-oat01-test")
    assert isinstance(t_oauth, AnthropicMessagesTransport)
    assert t_oauth._headers()["Authorization"] == "Bearer sk-ant-oat01-test"

    goog = get_provider("google")
    assert goog is not None
    t_g = create_transport(goog, "gemini-2.5-flash", api_key="gm-test")
    assert isinstance(t_g, GoogleGenAITransport)

    nv = get_provider("nvidia")
    assert nv is not None
    t_nv = create_transport(nv, "qwen/qwen4-35b-a3b", api_key="nv-test")
    assert isinstance(t_nv, OpenAICompatTransport)


@pytest.mark.asyncio
async def test_mcp_tool_adapter_mount_and_unmount() -> None:
    class FakeMCP:
        async def list_tools(self):
            return [{"name": "echo", "description": "Echo text", "inputSchema": {"type": "object"}}]

        async def call_tool(self, name: str, args: dict):
            return f"{name}:{args.get('text', '')}"

    reg = ToolRegistry()
    unmount = await mount_mcp_tools(reg, FakeMCP(), prefix="mcp_")
    assert reg.get("mcp_echo") is not None

    from harness.core.types import ToolCall

    res = await reg.execute(ToolCall(id="c1", name="mcp_echo", arguments={"text": "hi"}))
    assert res.ok and res.content == "echo:hi"

    unmount()
    assert reg.get("mcp_echo") is None
