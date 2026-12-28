# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/tools/code_mode.py - OpenCode-inspired single-step Python batch execution tool.

"""OpenCode-inspired programmatic `code_mode` tool (`run_python_batch`).

Allows the agent to execute a self-contained Python 3 script inside `workspace_root`
for multi-file inspections, data transformations, or batch edits + verification in
one single LLM turn instead of 10+ sequential tool round-trips.
"""

from __future__ import annotations

import asyncio
import pathlib
import subprocess
import sys

from ..base import ToolSpec


def make_code_mode_tool(workspace_root: pathlib.Path, *, default_timeout: float = 30.0) -> ToolSpec:
    root = workspace_root.resolve()

    async def run_python_batch(script: str, timeout_seconds: float = default_timeout) -> str:
        """Execute a Python script inside workspace_root and return stdout/stderr."""

        def _exec() -> str:
            from ...core.subproc import win_no_window_kwargs

            try:
                proc = subprocess.run(
                    [sys.executable, "-c", script],
                    cwd=str(root),
                    capture_output=True,
                    text=True,
                    timeout=timeout_seconds,
                    errors="replace",
                    **win_no_window_kwargs(),
                )
            except subprocess.TimeoutExpired as exc:
                parts = [f"exit=timeout({timeout_seconds}s)"]
                if exc.stdout:
                    parts.append(str(exc.stdout)[:2000])
                if exc.stderr:
                    parts.append("[stderr]\n" + str(exc.stderr)[:1000])
                return "\n".join(parts)

            parts: list[str] = []
            if proc.stdout:
                parts.append(proc.stdout.rstrip())
            if proc.stderr:
                parts.append("[stderr]\n" + proc.stderr.rstrip())
            body = "\n".join(parts)
            lines = body.splitlines()
            if len(lines) > 90:
                body = "\n".join(lines[:30] + [f"... [{len(lines) - 90} lines omitted] ..."] + lines[-60:])
            return f"exit={proc.returncode}\n{body}" if body else f"exit={proc.returncode}"

        return await asyncio.to_thread(_exec)

    return ToolSpec(
        name="run_python_batch",
        fn=run_python_batch,
        description=(
            "Run a Python 3 script in workspace_root to inspect, transform, or verify multiple files in 1 turn."
        ),
        parameters={
            "type": "object",
            "properties": {
                "script": {"type": "string"},
                "timeout_seconds": {"type": "number"},
            },
            "required": ["script"],
        },
        timeout_seconds=max(5.0, default_timeout + 5.0),
        access="exec",
        defer_loading=True,
    )
