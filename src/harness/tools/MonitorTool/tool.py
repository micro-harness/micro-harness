# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/tools/MonitorTool/tool.py - MonitorTool (`monitor`).

"""Condition-monitoring watch tool (`monitor`) for non-blocking shell watch loops."""

from __future__ import annotations

import asyncio
import pathlib

from ..base import ToolSpec


def make_monitor_tool(workspace_root: pathlib.Path) -> ToolSpec:
    root = workspace_root.resolve()

    async def monitor(command: str, timeout_seconds: float = 120.0, description: str = "") -> str:
        """Wait on a condition (e.g. an until-loop watching a file/port/URL) without blocking run_shell."""
        from ...core.subproc import win_no_window_kwargs
        from ..BashTool import find_git_bash

        dur = max(1.0, min(float(timeout_seconds), 300.0))
        bash = find_git_bash()
        if bash:
            proc = await asyncio.create_subprocess_exec(
                bash,
                "-lc",
                command,
                cwd=str(root),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                **win_no_window_kwargs(),
            )
        else:
            proc = await asyncio.create_subprocess_shell(
                command,
                cwd=str(root),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                **win_no_window_kwargs(),
            )
        try:
            out, _ = await asyncio.wait_for(proc.communicate(), timeout=dur)
            text = (out or b"").decode("utf-8", errors="replace")
            return f"Monitor finished (exit={proc.returncode}, desc={description or 'watch'}):\n{text[:4000]}"
        except asyncio.TimeoutError:
            proc.kill()
            return f"Monitor timed out after {dur:.0f}s (desc={description or 'watch'})."

    return ToolSpec(
        name="monitor",
        fn=monitor,
        description="Wait on a condition using an until-loop or watch command (up to 300s) without blocking `run_shell`.",
        parameters={
            "type": "object",
            "properties": {
                "command": {"type": "string", "description": "Watch/until-loop command to run."},
                "timeout_seconds": {"type": "number", "description": "Timeout in seconds (1-300)."},
                "description": {"type": "string", "description": "Short description of what is being monitored."},
            },
            "required": ["command"],
        },
        access="exec",
        defer_loading=True,
    )
