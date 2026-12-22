# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: tests/test_permissions.py - Tests/benchmark module (tests/test_permissions.py).

from __future__ import annotations

import pathlib

import pytest

from harness import Agent, PermissionMode, Runtime, tool
from harness.core.permissions import PermissionPolicy, parse_permission_mode
from harness.core.types import RunStatus, ToolCall
from harness.providers.base import ModelResponse
from harness.providers.mock import MockProvider


def test_parse_and_policy_matrix(tmp_path: pathlib.Path) -> None:
    ws = tmp_path / "workspace"
    ws.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    inside_file = ws / "ok.txt"
    outside_file = outside / "blocked.txt"

    assert parse_permission_mode("Read Only") == PermissionMode.READ_ONLY
    assert parse_permission_mode("Workspace Write") == PermissionMode.WORKSPACE_WRITE
    assert parse_permission_mode("Full access") == PermissionMode.FULL_ACCESS

    # Read Only blocks write & exec
    ro = PermissionPolicy(mode=PermissionMode.READ_ONLY, workspace_root=ws)
    assert ro.check_access(access="read", paths=[str(outside_file)])[0] is True
    assert ro.check_access(access="write", paths=[str(inside_file)])[0] is False
    assert ro.check_access(access="exec")[0] is False

    # Workspace Write allows inside workspace, blocks outside until granted via disposer
    ww = PermissionPolicy(mode=PermissionMode.WORKSPACE_WRITE, workspace_root=ws)
    assert ww.check_access(access="write", paths=[str(inside_file)])[0] is True
    assert ww.check_access(access="write", paths=[str(outside_file)])[0] is False

    dispose = ww.register_writable_root(outside)
    assert ww.check_access(access="write", paths=[str(outside_file)])[0] is True
    dispose()
    assert ww.check_access(access="write", paths=[str(outside_file)])[0] is False

    # Full access allows everything
    fa = PermissionPolicy(mode=PermissionMode.FULL_ACCESS, workspace_root=ws)
    assert fa.check_access(access="write", paths=[str(outside_file)])[0] is True
    assert fa.check_access(access="exec")[0] is True


@pytest.mark.asyncio
async def test_runtime_session_mode_switch_and_enforcement(tmp_path: pathlib.Path) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    outside_target = str(tmp_path / "escape.txt")
    inside_target = str(ws / "note.txt")

    @tool(access="write")
    def write_file_tool(path: str, text: str) -> str:
        return f"wrote:{path}"

    rt = Runtime(permission_mode="workspace-write", workspace_root=ws)
    presets = [p["label"] for p in rt.list_permission_presets()]
    assert presets == ["Read Only", "Workspace Write", "Full access"]

    events = []
    rt.event_bus.subscribe(lambda ev: events.append(ev.type))

    # 1. Workspace Write blocks escape path
    provider1 = MockProvider(
        responses=[
            ModelResponse(tool_calls=[ToolCall(id="c1", name="write_file_tool", arguments={"path": outside_target, "text": "x"})]),
            ModelResponse(content="blocked"),
        ]
    )
    agent = Agent(id="guard-agent", model=provider1, tools=(write_file_tool,))
    r1 = await rt.run(agent, "write outside", session_id="s1")
    assert r1.status == RunStatus.COMPLETED
    tmsg1 = [m for m in r1.messages if m.name == "write_file_tool"][0]
    assert "PERMISSION_DENIED" in tmsg1.content
    assert "workspace-write" in tmsg1.content

    # 2. Switch s1 to Read Only (s2 stays Workspace Write!)
    await rt.set_permission_mode("s1", "read-only")
    assert "permission.mode" in events
    assert rt.get_permission_policy("s2").mode == PermissionMode.WORKSPACE_WRITE

    provider2 = MockProvider(
        responses=[
            ModelResponse(tool_calls=[ToolCall(id="c2", name="write_file_tool", arguments={"path": inside_target, "text": "x"})]),
            ModelResponse(content="blocked-ro"),
        ]
    )
    r2 = await rt.run(agent.with_model(provider2), "write inside", session_id="s1")
    tmsg2 = [m for m in r2.messages if m.name == "write_file_tool"][0]
    assert "PERMISSION_DENIED" in tmsg2.content
    assert "read-only" in tmsg2.content

    # 3. Switch s1 to Full access -> escape path allowed
    await rt.set_permission_mode("s1", "full-access")
    provider3 = MockProvider(
        responses=[
            ModelResponse(tool_calls=[ToolCall(id="c3", name="write_file_tool", arguments={"path": outside_target, "text": "x"})]),
            ModelResponse(content="ok"),
        ]
    )
    r3 = await rt.run(agent.with_model(provider3), "write outside now", session_id="s1")
    tmsg3 = [m for m in r3.messages if m.name == "write_file_tool"][0]
    assert tmsg3.content == f"wrote:{outside_target}"
    rt.close()
