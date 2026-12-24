# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: tests/test_toolset_and_prompt.py - Tests/benchmark module (tests/test_toolset_and_prompt.py).

from __future__ import annotations

import asyncio
import pathlib

from harness import Agent, DEFAULT_SYSTEM_PROMPT, Runtime
from harness.providers.mock import MockProvider


def test_default_system_prompt_is_production_grade_and_clean() -> None:
    assert "What You Are For" in DEFAULT_SYSTEM_PROMPT
    assert "How You Decide" in DEFAULT_SYSTEM_PROMPT
    assert "Tool Usage Policy" in DEFAULT_SYSTEM_PROMPT
    assert "Subagent Delegation and Steering" in DEFAULT_SYSTEM_PROMPT
    assert "Editing and Engineering Discipline" in DEFAULT_SYSTEM_PROMPT
    assert "Code Review Mindset" in DEFAULT_SYSTEM_PROMPT
    assert "spawn_subagent" in DEFAULT_SYSTEM_PROMPT
    assert "<subagent_completion" in DEFAULT_SYSTEM_PROMPT
    # Must contain no em-dashes
    assert "\u2014" not in DEFAULT_SYSTEM_PROMPT


def test_runtime_wires_full_builtin_toolset(tmp_path: pathlib.Path) -> None:
    seen_tool_names: set[str] = set()

    class CapturingProvider(MockProvider):
        async def stream(self, messages, *, tools=None, temperature=None, max_tokens=None):
            for t in tools or []:
                fn = t.get("function", {})
                if fn.get("name"):
                    seen_tool_names.add(fn["name"])
            async for ch in super().stream(messages, tools=tools):
                yield ch

    async def _run() -> None:
        rt = Runtime(
            storage=tmp_path / "rt",
            workspace_root=tmp_path,
            enable_coding_tools=True,
            enable_todo=True,
            enable_web_tools=True,
            enable_goal_tools=True,
            enable_delegation=True,
        )
        agent = Agent(id="lead", model=CapturingProvider(), instructions=DEFAULT_SYSTEM_PROMPT)
        await rt.run(agent, "Check tools.", session_id="sess_tools")
        rt.close()

    asyncio.run(_run())

    expected = {
        "read_file",
        "write_file",
        "edit_file",
        "glob_files",
        "grep_text",
        "run_shell",
        "todo_write",
        "todo_read",
        "web_fetch",
        "update_goal",
        "get_goal",
        "spawn_subagent",
        "check_subagent",
        "wait_for_subagent",
    }
    assert expected.issubset(seen_tool_names), f"Missing tools: {expected - seen_tool_names}"
