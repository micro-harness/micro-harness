# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.

from __future__ import annotations

import asyncio
import os
import pathlib
import subprocess
from unittest.mock import patch

from harness.core.subproc import NO_WINDOW_FLAG, win_no_window_kwargs
from harness.tools.BashTool.tool import make_shell_tools
from harness.tools.CodeModeTool.tool import make_code_mode_tool


def test_win_no_window_kwargs_matches_platform() -> None:
    kw = win_no_window_kwargs()
    if os.name == "nt":
        assert kw == {"creationflags": subprocess.CREATE_NO_WINDOW}
        assert NO_WINDOW_FLAG == subprocess.CREATE_NO_WINDOW
        extra = subprocess.CREATE_NEW_PROCESS_GROUP
        assert win_no_window_kwargs(extra) == {
            "creationflags": subprocess.CREATE_NO_WINDOW | extra
        }
    else:
        assert kw == {}
        assert NO_WINDOW_FLAG == 0


def test_bash_tool_passes_no_window_flag_on_windows(tmp_path: pathlib.Path) -> None:
    run_shell_spec, _ = make_shell_tools(tmp_path)
    captured: list[dict[str, object]] = []

    class _FakeProc:
        returncode = 0

        async def communicate(self) -> tuple[bytes, bytes]:
            return (b"ok\n", b"")

    async def _spy(*args: object, **kwargs: object) -> _FakeProc:
        captured.append(dict(kwargs))
        return _FakeProc()

    with patch("harness.tools.BashTool.tool.asyncio.create_subprocess_exec", side_effect=_spy):
        out = asyncio.run(run_shell_spec.fn(command="echo hi"))
    assert "exit=0" in out
    assert len(captured) == 1
    if os.name == "nt":
        assert captured[0].get("creationflags") == subprocess.CREATE_NO_WINDOW
    else:
        assert "creationflags" not in captured[0]


def test_code_mode_tool_passes_no_window_flag_on_windows(tmp_path: pathlib.Path) -> None:
    spec = make_code_mode_tool(tmp_path)
    captured: list[dict[str, object]] = []

    def _spy(*args: object, **kwargs: object) -> subprocess.CompletedProcess[str]:
        captured.append(dict(kwargs))
        return subprocess.CompletedProcess(args=args[0], returncode=0, stdout="42\n", stderr="")

    with patch("harness.tools.CodeModeTool.tool.subprocess.run", side_effect=_spy):
        out = asyncio.run(spec.fn(script="print(42)"))
    assert "exit=0" in out
    assert len(captured) == 1
    if os.name == "nt":
        assert captured[0].get("creationflags") == subprocess.CREATE_NO_WINDOW
    else:
        assert "creationflags" not in captured[0]
