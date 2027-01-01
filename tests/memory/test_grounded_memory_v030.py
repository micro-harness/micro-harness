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


def test_version_is_0_4_11() -> None:
    assert __version__ == "0.4.19"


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


def test_atomic_topic_memory_and_no_readback_hint(tmp_path: pathlib.Path) -> None:
    tools = {t.name: t for t in make_memory_tools(tmp_path, workspace_root=tmp_path)}

    res = asyncio.run(
        tools["memory_write"].fn(
            name="feedback-no-emdashes",
            description="Never use em dashes in output across all sessions",
            content="Never write em dashes.\n\n**Why:** User requested it.\n**How to apply:** Use hyphens or colons.",
            memory_type="feedback",
            scope="global",
        )
    )
    assert "Saved memory (feedback)" in res
    assert "no need to read_file back" in res
    topic_file = tmp_path / "memory" / "feedback-no-emdashes.md"
    idx_file = tmp_path / "memory" / "MEMORY.md"
    assert topic_file.is_file()
    assert idx_file.is_file()
    topic_text = topic_file.read_text(encoding="utf-8")
    assert "name: feedback-no-emdashes" in topic_text
    assert "type: feedback" in topic_text
    assert "**Why:**" in topic_text

    # Upserting same slug must not duplicate index lines
    asyncio.run(
        tools["memory_write"].fn(
            name="feedback-no-emdashes",
            description="Updated hook without em dashes",
            content="Updated rule body.",
            memory_type="feedback",
            scope="global",
        )
    )
    idx_lines = [ln for ln in idx_file.read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert len(idx_lines) == 1
    assert "— " not in idx_lines[0]
    assert "Updated hook without em dashes" in idx_lines[0]

    # memory_read by slug and memory_search across topic files
    by_slug = asyncio.run(tools["memory_read"].fn(scope="global", name="feedback-no-emdashes"))
    assert "Updated rule body." in by_slug
    hits = asyncio.run(tools["memory_search"].fn(query="Updated rule body"))
    assert "feedback-no-emdashes.md" in hits


def test_prompt_no_emdashes_and_memory_dir_writable_and_thinking_persisted(tmp_path: pathlib.Path) -> None:
    from harness import Agent, DEFAULT_SYSTEM_PROMPT, Runtime
    from harness.core.types import ToolCall
    from harness.providers.base import ModelChunk, ModelResponse
    from harness.providers.mock import MockProvider

    assert "\u2014" not in DEFAULT_SYSTEM_PROMPT

    ws = tmp_path / "workspace"
    ws.mkdir()
    storage = tmp_path / "storage"
    mem_target = str((storage / "memory" / "note.md").resolve())

    class ThinkingMockProvider(MockProvider):
        async def stream(self, messages, *, tools=None, temperature=None, max_tokens=None):
            yield ModelChunk(thinking="Checking memory directory permissions.")
            yield (
                ModelChunk(
                    tool_calls=[
                        ToolCall(
                            id="call_mem_write",
                            name="write_file",
                            arguments={"path": mem_target, "content": "saved directly\n"},
                        )
                    ]
                )
                if not self.calls
                else ModelChunk(delta="Done.")
            )
            self.calls.append(list(messages))

    async def _run() -> tuple[list, str]:
        rt = Runtime(
            storage=storage,
            workspace_root=ws,
            permission_mode="workspace-write",
            enable_coding_tools=True,
        )
        agent = Agent(id="test-agent", model=ThinkingMockProvider())
        res = await rt.run(agent, "save note", session_id="sess_mem_perm")
        events = rt.memory.session_events(session_id="sess_mem_perm", limit=100) if rt.memory else []
        rt.close()
        return events, res.output

    events, out = asyncio.run(_run())
    assert out == "Done."
    assert (storage / "memory" / "note.md").read_text(encoding="utf-8") == "saved directly\n"
    thinking_events = [e for e in events if e.get("type") == "thinking.complete"]
    assert len(thinking_events) >= 1
    assert "Checking memory directory permissions." in thinking_events[0]["data"]["text"]
    tool_results = [e for e in events if e.get("type") == "tool.result"]
    assert any("no need to read_file back" in str(e["data"].get("content", "")) for e in tool_results)
