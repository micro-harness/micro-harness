# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: tests/test_toolset_and_prompt.py - Tests/benchmark module (tests/test_toolset_and_prompt.py).

from __future__ import annotations

import asyncio
import pathlib

from harness import Agent, DEFAULT_SYSTEM_PROMPT, Runtime
from harness.providers.mock import MockProvider


def test_default_system_prompt_is_production_grade_and_clean() -> None:
    assert "You are ZeroHarness, TrixSec's official CLI." in DEFAULT_SYSTEM_PROMPT
    assert "# Harness" in DEFAULT_SYSTEM_PROMPT
    assert "# Memory" in DEFAULT_SYSTEM_PROMPT
    assert "# Context management" in DEFAULT_SYSTEM_PROMPT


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
        "web_search",
        "web_fetch",
        "todo_write",
        "todo_read",
        "tool_search",
        "schedule_wakeup",
        "update_goal",
        "get_goal",
        "spawn_subagent",
        "check_subagent",
        "wait_for_subagent",
    }
    assert expected.issubset(seen_tool_names), f"Missing tools: {expected - seen_tool_names}"


def test_dynamic_tool_guidance_and_ddg_ad_filter_and_tool_search_schemas() -> None:
    import json
    from harness.context.prompts import assemble_system_prompt
    from harness.tools.base import ToolSpec
    from harness.tools.registry import ToolRegistry
    from harness.tools.tool_search import make_tool_search_tool
    from harness.tools.WebTools.tool import _DDGParser

    assembled = assemble_system_prompt(DEFAULT_SYSTEM_PROMPT, {"web_search", "web_fetch", "run_shell"})
    assert "Active tools:" in assembled
    assert "`web_search`" in assembled
    assert "${MH_TOOL_GUIDANCE}" not in assembled

    parser = _DDGParser()
    parser.feed(
        '<a class="result__a" href="https://duckduckgo.com/y.js?ad_domain=example.com">Sponsored Ad</a>'
        '<a class="result__a" href="https://github.com/TrixSec/">TrixSec GitHub</a>'
    )
    assert len(parser.results) == 1
    assert parser.results[0]["url"] == "https://github.com/TrixSec/"

    reg = ToolRegistry()
    reg.register(
        ToolSpec(
            name="demo_deferred",
            fn=lambda x: x,
            description="Demo deferred tool",
            parameters={"type": "object", "properties": {"x": {"type": "string"}}, "required": ["x"]},
            defer_loading=True,
        )
    )
    ts = make_tool_search_tool(reg)
    res = json.loads(ts.fn(query="select:demo_deferred"))
    assert res["activated"] == ["demo_deferred"]
    assert res["schemas"][0]["name"] == "demo_deferred"
    assert "x" in res["schemas"][0]["parameters"]["properties"]


def test_glob_skips_nested_git_and_node_modules_and_code_mode_deferred(tmp_path: pathlib.Path) -> None:
    from harness.tools.CodeModeTool.tool import make_code_mode_tool
    from harness.tools.GlobTool.tool import make_glob_tool

    nested_git = tmp_path / "repo_a" / ".git" / "logs"
    nested_git.mkdir(parents=True)
    (nested_git / "credential.py").write_text("junk\n", encoding="utf-8")

    nested_nm = tmp_path / "repo_a" / "node_modules" / "pkg"
    nested_nm.mkdir(parents=True)
    (nested_nm / "scanner.py").write_text("junk\n", encoding="utf-8")

    good = tmp_path / "telnet_brute"
    good.mkdir()
    (good / "TelnetScanner.py").write_text("print('ok')\n", encoding="utf-8")

    glob_tool = make_glob_tool(tmp_path)
    out = glob_tool.fn(pattern="**/*.py", path=str(tmp_path))
    assert "TelnetScanner.py" in out
    assert ".git" not in out
    assert "node_modules" not in out

    cm = make_code_mode_tool(tmp_path)
    assert cm.defer_loading is True
