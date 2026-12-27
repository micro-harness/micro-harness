# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: tests/test_v040_features.py - Tests for SessionMemory, autoDream, Fork/Presets, CtxInspect, and PromptSuggestion.

from __future__ import annotations

import pathlib

import pytest

from harness.core.agent import Agent
from harness.core.auto_dream import ConsolidationLock, build_consolidation_prompt
from harness.core.commands import execute_slash_command
from harness.core.context_inspect import analyze_context_usage, format_context_markdown
from harness.core.prompt_suggestion import generate_prompt_suggestion, should_filter_suggestion
from harness.core.runtime import Runtime
from harness.core.session_memory import (
    DEFAULT_SESSION_MEMORY_TEMPLATE,
    MAX_SECTION_LENGTH,
    analyze_section_sizes,
    build_session_memory_update_prompt,
    generate_section_reminders,
    is_session_memory_empty,
    load_session_memory,
    update_session_memory,
)
from harness.core.types import Message, Role
from harness.providers.base import ModelResponse
from harness.providers.mock import MockProvider
from harness.swarm.delegation import SubagentDelegator
from harness.swarm.presets import (
    READ_ONLY_DISALLOWED_TOOLS,
    build_fork_child_message,
    build_worktree_notice,
    is_in_fork_child,
    resolve_preset,
)
from harness.tools.base import tool as make_tool


def test_session_memory_template_and_budget_reminders() -> None:
    assert is_session_memory_empty(DEFAULT_SESSION_MEMORY_TEMPLATE)
    sizes = analyze_section_sizes(DEFAULT_SESSION_MEMORY_TEMPLATE)
    assert "# Current State" in sizes
    assert "# Errors & Corrections" in sizes
    assert generate_section_reminders(sizes, 200) == ""

    huge = "# Current State\n" + ("word " * (MAX_SECTION_LENGTH * 2))
    huge_sizes = analyze_section_sizes(huge)
    rem = generate_section_reminders(huge_sizes, 15_000)
    assert "CRITICAL:" in rem
    assert "# Current State" in rem

    prompt = build_session_memory_update_prompt(DEFAULT_SESSION_MEMORY_TEMPLATE, "/tmp/notes.md")
    assert "/tmp/notes.md" in prompt
    assert "# Current State" in prompt


@pytest.mark.asyncio
async def test_session_memory_update_persists(tmp_path: pathlib.Path) -> None:
    updated_doc = DEFAULT_SESSION_MEMORY_TEMPLATE.replace(
        "_What is actively being worked on right now? Pending tasks not yet completed. Immediate next steps._",
        "_What is actively being worked on right now? Pending tasks not yet completed. Immediate next steps._\nBuilding v0.4.0.",
    )
    mock = MockProvider([ModelResponse(content=updated_doc)])
    msgs = [
        Message(role=Role.USER, content="Implement v0.4.0 features"),
        Message(role=Role.ASSISTANT, content="Done implementing session memory."),
    ]
    res = await update_session_memory(mock, msgs, storage_dir=tmp_path, session_id="s1")
    assert res is not None and "Building v0.4.0." in res
    loaded = load_session_memory(tmp_path, "s1")
    assert not is_session_memory_empty(loaded)
    assert "Building v0.4.0." in loaded


def test_auto_dream_prompt_and_lock(tmp_path: pathlib.Path) -> None:
    p = build_consolidation_prompt(str(tmp_path / "mem"), str(tmp_path / "tx"), extra="Check auth fixes.")
    assert "Phase 1" in p and "Phase 4" in p
    assert "MEMORY.md" in p
    assert "Check auth fixes." in p

    lock = ConsolidationLock(tmp_path / "mem")
    assert lock.acquire() is True
    assert lock.acquire() is False  # second acquire blocked while active
    lock.release()
    assert lock.acquire() is True
    lock.release()


@pytest.mark.asyncio
async def test_presets_and_fork_subagent(tmp_path: pathlib.Path) -> None:
    explore = resolve_preset("Explore")
    assert explore is not None and explore.read_only
    assert "edit_file" in explore.disallowed_tools
    assert "write_file" in explore.disallowed_tools

    plan = resolve_preset("plan")
    assert plan is not None and plan.read_only
    ver = resolve_preset("Verification")
    assert ver is not None and "VERDICT: PASS" in ver.system_prompt

    fork_msg = build_fork_child_message("Audit runtime.py")
    assert "Scope:" in fork_msg
    assert "Directive: Audit runtime.py" in fork_msg
    assert is_in_fork_child([Message(role=Role.USER, content=fork_msg)])
    assert not is_in_fork_child([Message(role=Role.USER, content="normal prompt")])
    assert "worktree" in build_worktree_notice("/a", "/b").lower()

    @make_tool(name="write_file", description="dummy write")
    def dummy_write(path: str) -> str:
        return path

    @make_tool(name="read_file", description="dummy read")
    def dummy_read(path: str) -> str:
        return path

    rt = Runtime(storage=tmp_path)
    try:
        mock = MockProvider([ModelResponse(content="Found 3 files.")])
        delegator = SubagentDelegator(
            rt,
            default_model=mock,
            child_tools=(dummy_write, dummy_read),
        )
        handle = await delegator.spawn("Find config files", role="Explore")
        assert handle._task is not None
        await handle._task
        assert handle.status == "completed"
        assert "edit_file" in READ_ONLY_DISALLOWED_TOOLS
    finally:
        rt.close()


@pytest.mark.asyncio
async def test_context_inspect_and_slash_command(tmp_path: pathlib.Path) -> None:
    rt = Runtime(storage=tmp_path)
    try:
        agent = Agent(id="test", model=MockProvider([ModelResponse(content="ok")]))
        rep = analyze_context_usage(rt, session_id="s_ctx", model_id="nvidia:nemotron", max_tokens=128_000)
        md = format_context_markdown(rep)
        assert "## Context Usage" in md
        assert "System prompt" in md
        assert "Free space" in md

        cmd_res = await execute_slash_command("/context", runtime=rt, session_id="s_ctx", agent=agent)
        assert cmd_res["ok"] is True
        assert "| Category | Tokens | Percentage |" in cmd_res["output"]
    finally:
        rt.close()


@pytest.mark.asyncio
async def test_prompt_suggestion_filters_and_generation() -> None:
    assert should_filter_suggestion(None) is True
    assert should_filter_suggestion("") is True
    assert should_filter_suggestion("looks good!") is True
    assert should_filter_suggestion("Let me check the tests") is True
    assert should_filter_suggestion("What about the CSS?") is True
    assert should_filter_suggestion("silence") is True
    assert should_filter_suggestion("done") is True
    assert should_filter_suggestion("run the tests") is False
    assert should_filter_suggestion("commit and push this") is False

    msgs = [
        Message(role=Role.USER, content="Fix the bug and run tests"),
        Message(role=Role.ASSISTANT, content="I fixed the bug in app.py."),
    ]
    mock_ok = MockProvider([ModelResponse(content="run the tests")])
    assert await generate_prompt_suggestion(mock_ok, msgs) == "run the tests"

    mock_bad = MockProvider([ModelResponse(content="Thanks, looks great!")])
    assert await generate_prompt_suggestion(mock_bad, msgs) is None
