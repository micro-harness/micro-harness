# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: tests/test_v020_optimizations.py - Unit tests for v0.2.0 speed, tool compression, and microCompact optimizations.

from __future__ import annotations

import pathlib

from harness.architectures.react import _micro_compact_messages
from harness.core.repo_pulse import build_repo_pulse
from harness.core.types import Message, Role, ToolCall
from harness.tools.code_mode import make_code_mode_tool
from harness.tools.fs import make_fs_tools
from harness.tools.registry import ToolRegistry
from harness.tools.shell import _head_tail, _stderr_hint


def _tool_map(ws: pathlib.Path) -> dict[str, object]:
    return {t.name: t for t in make_fs_tools(ws)}


async def test_fuzzy_seek_sequence_and_inline_syntax(tmp_path: pathlib.Path) -> None:
    f = tmp_path / "app.py"
    f.write_text("def greet():\n    return “hello”\n", encoding="utf-8")
    tools = _tool_map(tmp_path)
    edit = tools["edit_file"]  # type: ignore[index]

    # Indentation + smart-quote differences should still match via 4-pass seek_sequence
    out = edit.fn("app.py", '  return "hello"', "    return 'world'")  # type: ignore[attr-defined]
    assert "Replaced 1 occurrence" in out
    assert "[syntax-error]" not in out
    assert "return 'world'" in f.read_text(encoding="utf-8")

    # Broken Python syntax should surface inline immediately
    bad = edit.fn("app.py", "    return 'world'", "    return ('unclosed'")  # type: ignore[attr-defined]
    assert "[syntax-error]" in bad


async def test_batched_read_files_multi_edit_and_verify_cmd(tmp_path: pathlib.Path) -> None:
    (tmp_path / "a.py").write_text("X = 1\n", encoding="utf-8")
    (tmp_path / "b.py").write_text("Y = 2\n", encoding="utf-8")
    tools = _tool_map(tmp_path)

    joined = tools["read_files"].fn(["a.py", "b.py"])  # type: ignore[attr-defined]
    assert "=== a.py ===" in joined and "1: X = 1" in joined
    assert "=== b.py ===" in joined and "1: Y = 2" in joined

    res = tools["multi_edit"].fn(  # type: ignore[attr-defined]
        [
            {"path": "a.py", "target": "X = 1", "replacement": "X = 10"},
            {"path": "b.py", "target": "Y = 2", "replacement": "Y = 20"},
        ],
        verify_cmd='python -c "import a,b; assert a.X + b.Y == 30; print(99)"',
    )
    assert "[verify exit=0]" in res
    assert "99" in res


def test_grep_context_lines_and_repo_pulse(tmp_path: pathlib.Path) -> None:
    (tmp_path / "mod.py").write_text("a = 1\nb = 2\ntarget = 3\nc = 4\n", encoding="utf-8")
    (tmp_path / "test_mod.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    tools = _tool_map(tmp_path)
    out = tools["grep_text"].fn("target", context_lines=1)  # type: ignore[attr-defined]
    assert "2: b = 2" in out and "3: target = 3" in out and "4: c = 4" in out

    pulse = build_repo_pulse(tmp_path)
    assert "<repo_pulse" in pulse
    assert "verify_cmd:" in pulse
    assert "3: target = 3" in pulse


async def test_read_deduplication_and_invalidation(tmp_path: pathlib.Path) -> None:
    p = tmp_path / "sample.py"
    p.write_text("line1\nline2\n", encoding="utf-8")
    reg = ToolRegistry()
    for t in make_fs_tools(tmp_path):
        reg.register(t)

    r1 = await reg.execute(ToolCall(id="1", name="read_file", arguments={"path": str(p)}))
    assert r1.ok and "1: line1" in r1.content

    r2 = await reg.execute(ToolCall(id="2", name="read_file", arguments={"path": str(p)}))
    assert r2.ok and "Unchanged since earlier read" in r2.content

    await reg.execute(
        ToolCall(id="3", name="edit_file", arguments={"path": str(p), "target": "line2", "replacement": "line2_new"})
    )
    r3 = await reg.execute(ToolCall(id="4", name="read_file", arguments={"path": str(p)}))
    assert r3.ok and "2: line2_new" in r3.content


async def test_code_mode_micro_compact_and_shell_helpers(tmp_path: pathlib.Path) -> None:
    cm = make_code_mode_tool(tmp_path)
    out = await cm.fn("import pathlib; pathlib.Path('x.txt').write_text('ok'); print('BATCH_OK')")
    assert "exit=0" in out and "BATCH_OK" in out

    big = "x" * 300
    msgs = [Message(role=Role.SYSTEM, content="sys")] + [
        Message(role=Role.TOOL, content=big, tool_call_id=f"c{i}", name="read_file") for i in range(6)
    ]
    compacted = _micro_compact_messages(msgs, keep_recent=2)
    assert "[Old read_file result cleared" in compacted[1].content
    assert compacted[-1].content == big

    long_txt = "\n".join(f"line_{i}" for i in range(150))
    capped = _head_tail(long_txt)
    assert "lines omitted" in capped and "line_0" in capped and "line_149" in capped
    assert "Module missing" in _stderr_hint(1, "ModuleNotFoundError: No module named 'foo'")
