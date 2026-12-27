# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: tests/test_core_and_plugins.py - Tests/benchmark module (tests/test_core_and_plugins.py).

from __future__ import annotations

import pathlib

import pytest

from harness import Agent, Budget, Runtime, tool
from harness.core.plugins import PluginHost
from harness.core.types import RunStatus, ToolCall, Usage
from harness.providers.base import ModelResponse
from harness.providers.mock import MockProvider


@pytest.mark.asyncio
async def test_plugin_disposers_and_waterfall_order() -> None:
    host = PluginHost()
    trace: list[str] = []

    async def high(val, nxt):
        trace.append("high:in")
        out = await nxt(val + 1)
        trace.append("high:out")
        return out

    async def low(val, nxt):
        trace.append("low:in")
        out = await nxt(val * 10)
        trace.append("low:out")
        return out

    dispose_high = host.hook("calc", high, priority=10)
    host.hook("calc", low, priority=1)

    res = await host.run_waterfall("calc", 2, lambda v: _ret(v))
    assert res == 30
    assert trace == ["high:in", "low:in", "low:out", "high:out"]

    dispose_high()
    trace.clear()
    res2 = await host.run_waterfall("calc", 2, lambda v: _ret(v))
    assert res2 == 20
    assert trace == ["low:in", "low:out"]


async def _ret(v):
    return v


@pytest.mark.asyncio
async def test_react_parallel_tools_and_spill(tmp_path: pathlib.Path) -> None:
    @tool
    def add(a: int, b: int) -> str:
        """Add two integers."""
        return str(a + b)

    @tool
    def huge_output() -> str:
        """Return output larger than spill threshold."""
        return "HEADER_" + ("x" * 2000) + "_TAIL"

    provider = MockProvider(
        responses=[
            ModelResponse(
                content="Calling tools...",
                tool_calls=[
                    ToolCall(id="tc_1", name="add", arguments={"a": 2, "b": 3}),
                    ToolCall(id="tc_2", name="huge_output", arguments={}),
                ],
                usage=Usage(input_tokens=10, output_tokens=5),
            ),
            ModelResponse(
                content="Done: 5",
                usage=Usage(input_tokens=20, output_tokens=4),
            ),
        ]
    )

    rt = Runtime(storage=tmp_path / "rt", spill_threshold_bytes=256)
    agent = Agent(id="coder", model=provider, tools=(add, huge_output))
    res = await rt.run(agent, "Compute and dump")

    assert res.status == RunStatus.COMPLETED
    assert res.output == "Done: 5"
    assert res.steps == 2
    assert res.usage.total_tokens == 39

    tool_msgs = [m for m in res.messages if m.name == "huge_output"]
    assert len(tool_msgs) == 1
    assert "truncated" in tool_msgs[0].content
    assert "spill://" in tool_msgs[0].content
    rt.close()


@pytest.mark.asyncio
async def test_budget_max_steps_stops_loop() -> None:
    def infinite_tool(messages, tools):
        return ModelResponse(
            content="",
            tool_calls=[ToolCall(id="tc", name="noop", arguments={})],
            usage=Usage(input_tokens=5, output_tokens=2),
        )

    @tool
    def noop() -> str:
        return "ok"

    rt = Runtime()
    agent = Agent(
        id="loopy",
        model=MockProvider(responder=infinite_tool),
        tools=(noop,),
        budget=Budget(max_steps=3),
    )
    res = await rt.run(agent, "Loop forever")
    assert res.status == RunStatus.FAILED
    assert res.steps == 3
    assert res.error and "max_steps" in res.error
