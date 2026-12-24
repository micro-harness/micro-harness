# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/tools/shell.py - Guarded shell execution tool with head+tail capping & error hints.

"""Guarded shell execution tool (`PowerShell` on Windows, `sh` on POSIX).

Includes smart head+tail capping so stack traces and test summaries at the end
are preserved, partial output capture on timeout, and actionable stderr hints.
"""

from __future__ import annotations

import asyncio
import atexit
from collections import deque
import os
import pathlib
import subprocess
import threading
import time
import uuid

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
    if "Cannot find path" in body and ("/s" in body or "/b" in body):
        return "\n[hint] PowerShell is active (not CMD): use `Get-ChildItem -Recurse` or `glob_files` instead of `dir /s`."
    return ""


def make_shell_tools(workspace_root: pathlib.Path, *, default_timeout: float = 30.0) -> tuple[ToolSpec, ToolSpec]:
    """Return `(run_shell, shell_job)` supporting both foreground and async background processes."""
    root = workspace_root.resolve()
    is_win = os.name == "nt"
    jobs: dict[str, dict[str, object]] = {}
    lock = threading.Lock()

    def _cleanup_all() -> None:
        with lock:
            for info in jobs.values():
                proc = info.get("proc")
                if isinstance(proc, subprocess.Popen) and proc.poll() is None:
                    try:
                        proc.terminate()
                        proc.wait(timeout=1.5)
                    except Exception:
                        try:
                            proc.kill()
                        except Exception:
                            pass

    atexit.register(_cleanup_all)

    def _spawn_bg(command: str) -> str:
        argv = (
            ["powershell", "-NoProfile", "-Command", command]
            if is_win
            else ["sh", "-c", command]
        )
        proc = subprocess.Popen(
            argv,
            cwd=str(root),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
            bufsize=1,
        )
        buf: deque[str] = deque(maxlen=400)

        def _pump() -> None:
            assert proc.stdout is not None
            try:
                for line in proc.stdout:
                    with lock:
                        buf.append(line.rstrip("\r\n"))
            except Exception:
                pass

        t = threading.Thread(target=_pump, daemon=True)
        t.start()
        jid = f"job_{uuid.uuid4().hex[:8]}"
        with lock:
            jobs[jid] = {
                "proc": proc,
                "buf": buf,
                "command": command,
                "started": time.time(),
            }
        return f"started job_id={jid} pid={proc.pid}"

    async def run_shell(
        command: str,
        timeout_seconds: float = default_timeout,
        background: bool = False,
    ) -> str:
        """Execute a shell command in the workspace root (or start in background when background=True)."""
        if background:
            return await asyncio.to_thread(_spawn_bg, command)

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
                parts.append("[hint] Command timed out; narrow scope, increase timeout_seconds, or pass background=true.")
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

    async def shell_job(
        action: str = "list",
        job_id: str = "",
        input_text: str = "",
        tail_lines: int = 80,
    ) -> str:
        """Manage background shell jobs: list, output, input, or kill."""
        act = (action or "list").strip().lower()
        with lock:
            if act == "list":
                if not jobs:
                    return "(no background shell jobs)"
                rows = []
                for jid, info in jobs.items():
                    proc = info["proc"]
                    assert isinstance(proc, subprocess.Popen)
                    rc = proc.poll()
                    status = "running" if rc is None else f"exit={rc}"
                    cmd_s = str(info["command"])[:60]
                    rows.append(f"{jid} | pid={proc.pid} | {status} | {cmd_s}")
                return "\n".join(rows)

            info = jobs.get(job_id)
            if info is None:
                return f"Error: unknown job_id {job_id!r}"
            proc = info["proc"]
            buf = info["buf"]
            assert isinstance(proc, subprocess.Popen)
            assert isinstance(buf, deque)

            if act == "output":
                rc = proc.poll()
                status = "running" if rc is None else f"exit={rc}"
                n = max(1, min(int(tail_lines or 80), 400))
                lines = list(buf)[-n:]
                body = "\n".join(lines) if lines else "(no output yet)"
                return f"{job_id} ({status})\n{body}"

            if act == "input":
                if proc.poll() is not None or proc.stdin is None:
                    return f"Error: job {job_id} is not running."
                try:
                    proc.stdin.write(input_text + "\n")
                    proc.stdin.flush()
                    return f"sent {len(input_text)} chars to {job_id}"
                except OSError as exc:
                    return f"Error sending input: {exc}"

            if act == "kill":
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=3.0)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                return f"killed {job_id} (exit={proc.poll()})"

        return "Error: action must be list, output, input, or kill."

    return (
        ToolSpec(
            name="run_shell",
            fn=run_shell,
            description=(
                f"Run a {'PowerShell' if is_win else 'POSIX sh'} command in the workspace root "
                "(set background=true for servers/watchers/long builds)."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "command": {"type": "string"},
                    "timeout_seconds": {"type": "number"},
                    "background": {"type": "boolean"},
                },
                "required": ["command"],
            },
            timeout_seconds=max(5.0, default_timeout + 5.0),
            access="exec",
        ),
        ToolSpec(
            name="shell_job",
            fn=shell_job,
            description="Inspect, send stdin to, list, or kill background jobs started via run_shell(background=true).",
            parameters={
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["list", "output", "input", "kill"]},
                    "job_id": {"type": "string"},
                    "input_text": {"type": "string"},
                    "tail_lines": {"type": "integer"},
                },
                "required": ["action"],
            },
            access="exec",
        ),
    )


def make_shell_tool(workspace_root: pathlib.Path, *, default_timeout: float = 30.0) -> ToolSpec:
    return make_shell_tools(workspace_root, default_timeout=default_timeout)[0]
