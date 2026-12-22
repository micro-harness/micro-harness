# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/tools/shell.py - Guarded shell execution tool (`PowerShell` on Windows, `sh` on POSIX).

"""Guarded shell execution tool (`PowerShell` on Windows, `sh` on POSIX).

Matches deepseek-harness `standard.patch.yml` platform selection. Output passes
through `SpillStore` automatically via `ToolRegistry`.
"""

from __future__ import annotations

import asyncio
import os
import pathlib
import subprocess

from .base import ToolSpec


def make_shell_tool(workspace_root: pathlib.Path, *, default_timeout: float = 30.0) -> ToolSpec:
    root = workspace_root.resolve()
    is_win = os.name == "nt"

    async def run_shell(command: str, timeout_seconds: float = default_timeout) -> str:
        """Execute a shell command in the workspace root and return combined output."""
        argv = (
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", command]
            if is_win
            else ["sh", "-c", command]
        )

        def _exec() -> str:
            proc = subprocess.run(
                argv,
                cwd=str(root),
                capture_output=True,
                text=True,
                timeout=timeout_seconds,
                errors="replace",
            )
            parts: list[str] = []
            if proc.stdout:
                parts.append(proc.stdout.rstrip())
            if proc.stderr:
                parts.append("[stderr]\n" + proc.stderr.rstrip())
            body = "\n".join(parts)
            return f"exit={proc.returncode}\n{body}" if body else f"exit={proc.returncode}"

        return await asyncio.to_thread(_exec)

    return ToolSpec(
        name="run_shell",
        fn=run_shell,
        description=(
            f"Run a {'PowerShell' if is_win else 'POSIX sh'} command in the workspace root."
        ),
        parameters={
            "type": "object",
            "properties": {
                "command": {"type": "string"},
                "timeout_seconds": {"type": "number"},
            },
            "required": ["command"],
        },
        timeout_seconds=max(5.0, default_timeout + 5.0),
        access="exec",
    )
