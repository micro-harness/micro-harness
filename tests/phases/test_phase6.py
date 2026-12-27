# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: tests/test_phase6.py - Tests/benchmark module (tests/test_phase6.py).

from __future__ import annotations

import pathlib

import pytest

from harness import Agent, Runtime
from harness.core.guards import RepeatToolGuard
from harness.core.types import ToolCall
from harness.providers.base import ModelResponse
from harness.providers.mock import MockProvider
from harness.tools.fs import make_fs_tools
from harness.tools.registry import ToolRegistry
from harness.tools.shell import make_shell_tool


@pytest.mark.asyncio
async def test_fs_and_shell_tools_with_permissions(tmp_path: pathlib.Path) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    reg = ToolRegistry()
    for ts in make_fs_tools(ws):
        reg.register(ts)
    reg.register(make_shell_tool(ws))

    # Write -> Read -> Edit -> Glob -> Grep -> Shell
    r_w = await reg.execute(ToolCall(id="1", name="write_file", arguments={"path": "app.py", "content": "x = 1\nprint(x)\n"}))
    assert r_w.ok
    r_r = await reg.execute(ToolCall(id="2", name="read_file", arguments={"path": "app.py", "start_line": 1, "end_line": 2}))
    assert r_r.ok and "1: x = 1" in r_r.content
    r_e = await reg.execute(ToolCall(id="3", name="edit_file", arguments={"path": "app.py", "target": "x = 1", "replacement": "x = 42"}))
    assert r_e.ok
    r_g = await reg.execute(ToolCall(id="4", name="glob_files", arguments={"pattern": "*.py"}))
    assert "app.py" in r_g.content
    r_gr = await reg.execute(ToolCall(id="5", name="grep_text", arguments={"pattern": "x = 42"}))
    assert "app.py:1:" in r_gr.content
    r_sh = await reg.execute(ToolCall(id="6", name="run_shell", arguments={"command": "python app.py"}))
    assert r_sh.ok and "exit=0" in r_sh.content and "42" in r_sh.content


@pytest.mark.asyncio
async def test_repeat_tool_guard_emits_context_injection(tmp_path: pathlib.Path) -> None:
    rt = Runtime(
        workspace_root=tmp_path,
        enable_coding_tools=True,
        repeat_guard=True,
        repeat_guard_thresholds=(2, 3),
    )
    events = []
    rt.event_bus.subscribe(lambda ev: events.append(ev))

    provider = MockProvider(
        responses=[
            ModelResponse(tool_calls=[ToolCall(id="1", name="glob_files", arguments={"pattern": "*.py"})]),
            ModelResponse(tool_calls=[ToolCall(id="2", name="glob_files", arguments={"pattern": "*.py"})]),
            ModelResponse(tool_calls=[ToolCall(id="3", name="glob_files", arguments={"pattern": "*.py"})]),
            ModelResponse(content="stopping loop"),
        ]
    )
    await rt.run(Agent(id="loop", model=provider), "find py", session_id="s_rep")
    rems = [e for e in events if e.type == "context.injection" and e.data["source"] == "repeat-tool-reminder"]
    assert len(rems) == 2
    assert rems[0].data["consecutive_calls"] == 2
    assert rems[1].data["consecutive_calls"] == 3
    assert "Repeated tool call detected" in rems[1].data["sections"][0]["text"]
    rt.close()
