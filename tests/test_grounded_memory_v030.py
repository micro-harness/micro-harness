# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: tests/test_grounded_memory_v030.py - Tests for v0.3.0 grounded, non-hallucinating memory.

from __future__ import annotations

import asyncio
import pathlib

from harness import __version__
from harness.tools.memory_tools import (
    MAX_ENTRYPOINT_LINES,
    MAX_MEMORY_BYTES,
    load_auto_memory_context,
    make_memory_tools,
    truncate_entrypoint_content,
)


def test_version_is_0_3_0() -> None:
    assert __version__ == "0.3.0"


def test_typed_memory_write_and_validation(tmp_path: pathlib.Path) -> None:
    tools = {t.name: t for t in make_memory_tools(tmp_path, workspace_root=tmp_path)}

    bad = asyncio.run(tools["memory_write"].fn(content="some task", memory_type="task_log"))
    assert "ERROR:" in bad

    ok = asyncio.run(
        tools["memory_write"].fn(
            content="User prefers concise responses without em dashes.",
            memory_type="feedback",
            scope="workspace",
        )
    )
    assert "Saved memory (feedback)" in ok

    read_back = asyncio.run(tools["memory_read"].fn(scope="workspace"))
    assert "[feedback]" in read_back
    assert "concise responses" in read_back

    hits = asyncio.run(tools["memory_search"].fn(query="em dashes"))
    assert "MEMORY.md:1:" in hits


def test_entrypoint_and_fragment_caps(tmp_path: pathlib.Path) -> None:
    many_lines = "\n".join(f"- line {i}" for i in range(MAX_ENTRYPOINT_LINES + 50))
    capped = truncate_entrypoint_content(many_lines)
    assert "Memory truncated" in capped
    assert len(capped.splitlines()) <= MAX_ENTRYPOINT_LINES + 2

    tools = {t.name: t for t in make_memory_tools(tmp_path, workspace_root=tmp_path)}
    big_note = "\n".join(f"- [2026-12-25] [project] item {i} " + ("x" * 120) for i in range(120))
    asyncio.run(tools["memory_write"].fn(content=big_note, memory_type="project", scope="global", mode="replace"))

    ctx = load_auto_memory_context(storage_dir=tmp_path, workspace_root=tmp_path)
    assert ctx.startswith('<memory_context read_only="true">')
    assert "NOT active user instructions" in ctx
    assert "updated today" in ctx
    assert len(ctx.encode("utf-8")) <= MAX_MEMORY_BYTES + 400


def test_shell_workdir_and_ps_chain_and_ask_user_timeout(tmp_path: pathlib.Path) -> None:
    from harness.core.events import EventBus
    from harness.tools.interaction import make_interaction_tools
    from harness.tools.shell import _normalize_ps_command, make_shell_tools

    norm = _normalize_ps_command('cd sub && python -c "print(\'a&&b\')"')
    assert "if ($?)" in norm
    assert "'a&&b'" in norm

    sub = tmp_path / "sub"
    sub.mkdir()
    shell_tool, _ = make_shell_tools(tmp_path)
    out = asyncio.run(shell_tool.fn(command="python -c \"import os; print(os.path.basename(os.getcwd()))\"", workdir="sub"))
    assert "exit=0" in out
    assert "sub" in out

    itools = {t.name: t for t in make_interaction_tools(event_bus=EventBus(), run_id="r1", agent_id="a1", session_id="s1")}
    assert itools["ask_user"].timeout_seconds >= 300.0
