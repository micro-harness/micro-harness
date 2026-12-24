# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/tools/shell.py - Guarded shell execution tool with head+tail capping & error hints.

"""Guarded shell execution tool (`PowerShell` on Windows, `sh` on POSIX).

Includes smart head+tail capping so stack traces and test summaries at the end
are preserved, partial output capture on timeout, and actionable stderr hints.
"""

from __future__ import annotations

import asyncio
import os
import pathlib
import subprocess

from .base import ToolSpec


def _head_tail(text: str, *, head: int = 30, tail: int = 60) -> str:
    lines = text.splitlines()
    if len(lines) <= head + tail + 10:
        return text
    omitted = len(lines) - head - tail
    return "\n".join(lines[:head] + [f"... [{omitted} lines omitted] ..."] + lines[-tail:])


def _stderr_hint(returncode: int, body: str) -> str:
    if returncode == 0 or not body:
        return ""
    if "ModuleNotFoundError" in body or "No module named" in body:
        return "\n[hint] Module missing: verify working directory, PYTHONPATH, or sys.path."
    if "SyntaxError" in body or "IndentationError" in body:
        return "\n[hint] Syntax error detected: inspect the reported file and line before re-running."
    if "command not found" in body or "is not recognized" in body:
        return "\n[hint] Command not on PATH: check installed binary name (e.g. python3 vs python)."
    if "PermissionError" in body or "Permission denied" in body:
        return "\n[hint] Permission error: check target path or permissions."
    return ""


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
            try:
                proc = subprocess.run(
                    argv,
                    cwd=str(root),
                    capture_output=True,
                    text=True,
                    timeout=timeout_seconds,
                    errors="replace",
                )
            except subprocess.TimeoutExpired as exc:
                parts: list[str] = [f"exit=timeout({timeout_seconds}s)"]
                if exc.stdout:
                    out_s = exc.stdout.decode("utf-8", errors="replace") if isinstance(exc.stdout, bytes) else str(exc.stdout)
                    parts.append(_head_tail(out_s.rstrip()))
                if exc.stderr:
                    err_s = exc.stderr.decode("utf-8", errors="replace") if isinstance(exc.stderr, bytes) else str(exc.stderr)
                    parts.append("[stderr]\n" + _head_tail(err_s.rstrip()))
                parts.append("[hint] Command timed out; narrow scope or increase timeout_seconds.")
                return "\n".join(parts)

            parts = []
            if proc.stdout:
                parts.append(_head_tail(proc.stdout.rstrip()))
            if proc.stderr:
                parts.append("[stderr]\n" + _head_tail(proc.stderr.rstrip()))
            body = "\n".join(parts)
            hint = _stderr_hint(proc.returncode, body)
            return f"exit={proc.returncode}\n{body}{hint}" if body else f"exit={proc.returncode}"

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
