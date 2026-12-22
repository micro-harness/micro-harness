# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: tests/test_standard_plugins.py - Tests/benchmark module (tests/test_standard_plugins.py).

from __future__ import annotations

import json
import pathlib

import pytest

from harness import Agent, Runtime
from harness.core.instructions import AgentInstructionsPlugin
from harness.core.types import ToolCall
from harness.providers.base import ModelResponse
from harness.providers.mock import MockProvider
from harness.tools.todo import TodoStore


def test_agent_instructions_dedup_order_and_budget(tmp_path: pathlib.Path) -> None:
    root = tmp_path / "repo"
    (root / ".git").mkdir(parents=True)
    sub = root / "pkg"
    sub.mkdir()

    (root / "AGENTS.md").write_text("Root rule: use pytest.", encoding="utf-8")
    # Identical trimmed content -> deduplicated
    (root / "CLAUDE.md").write_text("  Root rule: use pytest.\n", encoding="utf-8")
    (sub / "AGENTS.md").write_text("Sub rule: use __slots__.", encoding="utf-8")

    plugin = AgentInstructionsPlugin(max_bytes=65_536)
    payload = plugin.load(sub)
    assert payload is not None
    assert payload["files"] == ["AGENTS.md", "pkg/AGENTS.md"]
    assert payload["text"].index("Root rule") < payload["text"].index("Sub rule")

    # Tight budget omits broader file before truncating more specific file
    tight = AgentInstructionsPlugin(max_bytes=60)
    clipped = tight.load(sub)
    assert clipped is not None
    assert clipped["files"] == ["pkg/AGENTS.md"]


@pytest.mark.asyncio
async def test_runtime_standard_plugins_emit_events(tmp_path: pathlib.Path) -> None:
    ws = tmp_path / "proj"
    (ws / ".git").mkdir(parents=True)
    (ws / "AGENTS.md").write_text("Always return JSON.", encoding="utf-8")

    rt = Runtime(
        workspace_root=ws,
        agent_instructions=True,
        enable_todo=True,
    )
    events = []
    rt.event_bus.subscribe(lambda ev: events.append(ev))

    provider = MockProvider(
        responses=[
            ModelResponse(
                tool_calls=[
                    ToolCall(
                        id="t1",
                        name="todo_write",
                        arguments={
                            "todos": [
                                {"id": "1", "content": "Inspect code", "status": "completed"},
                                {"id": "2", "content": "Run tests", "status": "in_progress"},
                            ]
                        },
                    )
                ]
            ),
            ModelResponse(content='{"ok": true}'),
        ]
    )
    agent = Agent(id="std", model=provider)
    await rt.run(agent, "Check repo", session_id="s_std")

    ctx_events = [e for e in events if e.type == "context.injection" and e.data["source"] == "agent-instructions"]
    assert len(ctx_events) == 1
    assert "Always return JSON." in ctx_events[0].data["sections"][0]["text"]

    todo_events = [e for e in events if e.type == "todo.updated"]
    assert len(todo_events) == 1
    assert len(todo_events[0].data["todos"]) == 2
    assert rt.todos.as_dicts("s_std")[0]["status"] == "completed"
    rt.close()


def test_todo_parallel_in_progress_guard() -> None:
    store = TodoStore(allow_parallel_in_progress=False)
    with pytest.raises(ValueError):
        store.set(
            "s1",
            [
                {"content": "a", "status": "in_progress"},
                {"content": "b", "status": "in_progress"},
            ],
        )
