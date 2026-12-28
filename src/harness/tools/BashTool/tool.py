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
import shutil
import subprocess
import threading
import time
import uuid

from ..base import ToolSpec


def _head_tail(text: str, *, head: int = 250, tail: int = 250, max_chars: int = 30_000) -> str:
    if len(text) <= max_chars:
        lines = text.splitlines()
        if len(lines) <= head + tail + 10:
            return text
    lines = text.splitlines()
    if len(lines) > head + tail + 10:
        omitted = len(lines) - head - tail
        text = "\n".join(lines[:head] + [f"... [{omitted} lines omitted] ..."] + lines[-tail:])
    if len(text) > max_chars:
        half = max_chars // 2
        text = text[:half] + f"\n... [{len(text) - max_chars} chars omitted] ...\n" + text[-half:]
    return text


import re


def interpret_command_result(command: str, exit_code: int, stdout: str = "", stderr: str = "") -> tuple[bool, str | None]:
    """Interpret shell exit codes using command-specific semantics (`grep`/`rg`/`diff`/`find`/`test`)."""
    segs = re.split(r"\s*(?:\|\||&&|\||;)\s*", (command or "").strip())
    last_cmd = (segs[-1] if segs else command or "").strip()
    base = (last_cmd.split()[0] if last_cmd else "").lower()
    if base.endswith(".exe"):
        base = base[:-4]
    if base in ("grep", "rg"):
        return (exit_code >= 2, "No matches found" if exit_code == 1 else None)
    if base == "find":
        return (exit_code >= 2, "Some directories were inaccessible" if exit_code == 1 else None)
    if base == "diff":
        return (exit_code >= 2, "Files differ" if exit_code == 1 else None)
    if base in ("test", "["):
        return (exit_code >= 2, "Condition is false" if exit_code == 1 else None)
    return (exit_code != 0, f"Command failed with exit code {exit_code}" if exit_code != 0 else None)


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


def _split_unquoted_and(command: str) -> list[str]:
    """Split shell command on unquoted `&&` so PowerShell 5.1 can chain safely."""
    parts: list[str] = []
    buf: list[str] = []
    in_s = False
    in_d = False
    i = 0
    n = len(command)
    while i < n:
        ch = command[i]
        if ch == "'" and not in_d:
            in_s = not in_s
            buf.append(ch)
            i += 1
        elif ch == '"' and not in_s:
            in_d = not in_d
            buf.append(ch)
            i += 1
        elif ch == "\\" and in_d and i + 1 < n:
            buf.append(ch)
            buf.append(command[i + 1])
            i += 2
        elif not in_s and not in_d and command[i : i + 2] == "&&":
            seg = "".join(buf).strip()
            if seg:
                parts.append(seg)
            buf = []
            i += 2
        else:
            buf.append(ch)
            i += 1
    tail = "".join(buf).strip()
    if tail:
        parts.append(tail)
    return parts


def _normalize_ps_command(command: str) -> str:
    segs = _split_unquoted_and(command)
    if len(segs) <= 1:
        return command
    expr = segs[0]
    for seg in segs[1:]:
        expr = f"{expr}; if ($?) {{ {seg} }}"
    return expr


def find_git_bash() -> str | None:
    """Locate Git Bash on Windows (prefer real Git Bash over WindowsApps WSL stub)."""
    if os.name != "nt":
        return None
    for cand in (
        r"C:\Program Files\Git\bin\bash.exe",
        r"C:\Program Files (x86)\Git\bin\bash.exe",
        r"C:\Git\bin\bash.exe",
    ):
        if pathlib.Path(cand).is_file():
            return cand
    found = shutil.which("bash")
    if found and "WindowsApps" not in found and pathlib.Path(found).is_file():
        return found
    return None


def make_shell_tools(
    workspace_root: pathlib.Path,
    *,
    default_timeout: float = 120.0,
    on_job_exit: Any | None = None,
) -> tuple[ToolSpec, ToolSpec]:
    """Return `(run_shell, shell_job)` supporting both foreground and async background processes."""
    root = workspace_root.resolve()
    is_win = os.name == "nt"
    git_bash = find_git_bash() if is_win else None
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

    def _resolve_cwd(workdir: str) -> pathlib.Path:
        if not workdir or not workdir.strip():
            return root
        cand = pathlib.Path(workdir.strip())
        cand = (root / cand).resolve() if not cand.is_absolute() else cand.resolve()
        if not cand.is_dir():
            raise ValueError(f"workdir does not exist or is not a directory: {cand}")
        return cand

    def _build_argv(command: str) -> list[str]:
        if git_bash:
            return [git_bash, "-c", command]
        if is_win:
            return ["powershell", "-NoProfile", "-NonInteractive", "-Command", _normalize_ps_command(command)]
        return ["sh", "-c", command]

    def _spawn_bg(command: str, cwd: pathlib.Path) -> str:
        from ...core.subproc import win_no_window_kwargs

        argv = _build_argv(command)
        proc = subprocess.Popen(
            argv,
            cwd=str(cwd),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
            bufsize=1,
            **win_no_window_kwargs(),
        )
        buf: deque[str] = deque(maxlen=400)

        jid = f"job_{uuid.uuid4().hex[:8]}"

        def _pump() -> None:
            assert proc.stdout is not None
            try:
                for line in proc.stdout:
                    with lock:
                        buf.append(line.rstrip("\r\n"))
            except Exception:
                pass
            rc = proc.wait()
            if on_job_exit is not None:
                with lock:
                    tail = "\n".join(list(buf)[-40:])
                try:
                    on_job_exit(jid, rc, tail)
                except Exception:
                    pass

        t = threading.Thread(target=_pump, daemon=True)
        t.start()
        with lock:
            jobs[jid] = {
                "proc": proc,
                "buf": buf,
                "thread": t,
                "command": command,
                "started": time.time(),
            }
        return f"started job_id={jid} pid={proc.pid}"

    async def run_shell(
        command: str,
        timeout_seconds: float = default_timeout,
        background: bool = False,
        workdir: str = "",
    ) -> str:
        """Execute a shell command in the workspace root or `workdir`."""
        try:
            cwd = _resolve_cwd(workdir)
        except ValueError as exc:
            return f"ERROR: {exc}"
        if background:
            return await asyncio.to_thread(_spawn_bg, command, cwd)

        argv = _build_argv(command)

        from ...core.subproc import win_no_window_kwargs

        proc = await asyncio.create_subprocess_exec(
            *argv,
            cwd=str(cwd),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            **win_no_window_kwargs(),
        )
        try:
            out_b, err_b = await asyncio.wait_for(proc.communicate(), timeout=timeout_seconds)
        except asyncio.CancelledError:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
            try:
                await asyncio.wait_for(proc.wait(), timeout=2.0)
            except Exception:
                pass
            raise
        except asyncio.TimeoutError:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
            try:
                out_b, err_b = await asyncio.wait_for(proc.communicate(), timeout=2.0)
            except Exception:
                out_b, err_b = b"", b""
            parts: list[str] = [f"exit=timeout({timeout_seconds}s)"]
            if out_b:
                parts.append(_head_tail(out_b.decode("utf-8", errors="replace").rstrip()))
            if err_b:
                parts.append("[stderr]\n" + _head_tail(err_b.decode("utf-8", errors="replace").rstrip()))
            parts.append("[hint] Command timed out; narrow scope, increase timeout_seconds, or pass background=true.")
            return "\n".join(parts)

        out_s = (out_b or b"").decode("utf-8", errors="replace")
        err_s = (err_b or b"").decode("utf-8", errors="replace")
        rc = int(proc.returncode or 0)
        parts = []
        if out_s:
            parts.append(_head_tail(out_s.rstrip()))
        if err_s:
            parts.append("[stderr]\n" + _head_tail(err_s.rstrip()))
        body = "\n".join(parts)
        is_err, sem_msg = interpret_command_result(command, rc, out_s, err_s)
        if not is_err and sem_msg and not body:
            return f"exit={rc} ({sem_msg})"
        hint = _stderr_hint(rc, body) if is_err else ""
        if sem_msg and not is_err:
            return f"exit={rc} ({sem_msg})\n{body}" if body else f"exit={rc} ({sem_msg})"
        return f"exit={rc}\n{body}{hint}" if body else f"exit={rc}"

    async def shell_job(
        action: str = "list",
        job_id: str = "",
        input_text: str = "",
        tail_lines: int = 80,
        timeout_seconds: float = 30.0,
    ) -> str:
        """Manage background shell jobs: list, output, wait, input, or kill."""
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
            pump = info.get("thread")
            assert isinstance(proc, subprocess.Popen)
            assert isinstance(buf, deque)

        if act == "wait":
            timeout = max(0.0, min(float(timeout_seconds), 600.0))
            try:
                await asyncio.to_thread(proc.wait, timeout=timeout)
                if isinstance(pump, threading.Thread):
                    await asyncio.to_thread(pump.join, 1.0)
            except subprocess.TimeoutExpired:
                pass
            with lock:
                n = max(1, min(int(tail_lines or 80), 400))
                lines = list(buf)[-n:]
            rc = proc.poll()
            status = "running" if rc is None else f"exit={rc}"
            body = "\n".join(lines) if lines else "(no output yet)"
            return f"{job_id} ({status})\n{body}"

        with lock:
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

        return "Error: action must be list, output, wait, input, or kill."

    return (
        ToolSpec(
            name="run_shell",
            fn=run_shell,
            description=(
                f"Executes a {'Git Bash (POSIX sh)' if git_bash else ('PowerShell' if is_win else 'POSIX sh')} command and returns its output.\n\n"
                + (
                    "Use POSIX Git Bash syntax: forward slashes or quoted paths, `/dev/null` not `NUL`, `$VAR` not `%VAR%` or `$env:VAR` "
                    "(never use cmd.exe syntax like `dir /b`, `cd /d`, or `for %d`).\n"
                    if git_bash
                    else ""
                )
                + "- IMPORTANT: Avoid using this tool to run `find`, `grep`, `cat`, `head`, `tail`, `sed`, `awk`, or `echo` commands, unless explicitly instructed or after you have verified that a dedicated tool cannot accomplish your task. Instead, use the appropriate dedicated tool (`read_file`, `glob_files`, `grep_text`, `edit_file`, `write_file`).\n"
                "- Command output is displayed to you, not reliably to the user.\n"
                "- `background=true` runs the command detached: it keeps running across turns; inspect or kill it via `shell_job`.\n\n"
                "# Git\n"
                "- Interactive flags (`-i`, e.g. `git rebase -i`, `git add -i`) are not supported.\n"
                "- Commit or push only when the user asks.\n"
                "- Do not commit files that likely contain secrets (.env, credentials.json, etc)."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "command": {"type": "string"},
                    "workdir": {"type": "string", "description": "Optional working directory relative to workspace root."},
                    "timeout_seconds": {"type": "number"},
                    "background": {"type": "boolean"},
                },
                "required": ["command"],
            },
            timeout_seconds=max(605.0, default_timeout + 5.0),
            access="exec",
        ),
        ToolSpec(
            name="shell_job",
            fn=shell_job,
            description="Inspect, send stdin to, list, or kill background jobs started via run_shell(background=true).",
            parameters={
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["list", "output", "wait", "input", "kill"]},
                    "job_id": {"type": "string"},
                    "input_text": {"type": "string"},
                    "tail_lines": {"type": "integer"},
                    "timeout_seconds": {"type": "number", "description": "Maximum wait duration for action=wait, capped at 600 seconds."},
                },
                "required": ["action"],
            },
            access="exec",
        ),
    )


def make_shell_tool(workspace_root: pathlib.Path, *, default_timeout: float = 30.0) -> ToolSpec:
    return make_shell_tools(workspace_root, default_timeout=default_timeout)[0]
