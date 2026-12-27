# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/tools/shared/ripgrep.py - Native ripgrep (rg) subprocess runner with 20s timeout and partial results.

"""Native `rg` (ripgrep) runner with hard timeout, clean subprocess kill, and partial result streaming."""

from __future__ import annotations

from dataclasses import dataclass
import os
import shutil
import subprocess
import threading

DEFAULT_SEARCH_TIMEOUT_S = 20.0
MAX_STREAM_BYTES = 10_000_000  # 10 MB safety cap

VCS_EXCLUDES: tuple[str, ...] = (
    "!.git",
    "!.svn",
    "!.hg",
    "!__pycache__",
    "!.pytest_cache",
    "!node_modules",
    "!.venv",
    "!venv",
    "!site-packages",
)

WINDOWS_SYSTEM_SKIP_DIRS: frozenset[str] = frozenset({
    "Windows",
    "Program Files",
    "Program Files (x86)",
    "ProgramData",
    "$Recycle.Bin",
    "System Volume Information",
    "Recovery",
    "PerfLogs",
})


@dataclass(slots=True)
class RipgrepResult:
    lines: list[str]
    stderr: str
    returncode: int
    timed_out: bool = False


def get_search_timeout_seconds(override: float | None = None) -> float:
    if override is not None and override > 0:
        return float(override)
    raw = os.environ.get("MICRO_HARNESS_SEARCH_TIMEOUT_SECONDS", "").strip()
    if raw:
        try:
            val = float(raw)
            if val > 0:
                return val
        except ValueError:
            pass
    return DEFAULT_SEARCH_TIMEOUT_S


def find_ripgrep() -> str | None:
    """Return path to system `rg` binary if available (honors `MICRO_HARNESS_DISABLE_RIPGREP=1`)."""
    if os.environ.get("MICRO_HARNESS_DISABLE_RIPGREP", "").strip().lower() in ("1", "true", "yes"):
        return None
    return shutil.which("rg")


def split_glob_patterns(raw_glob: str) -> list[str]:
    """Split glob string on whitespace or commas outside `{...}` brace groups."""
    if not raw_glob or not raw_glob.strip():
        return []
    out: list[str] = []
    cur: list[str] = []
    depth = 0
    for ch in raw_glob.strip():
        if ch == "{":
            depth += 1
            cur.append(ch)
        elif ch == "}":
            depth = max(0, depth - 1)
            cur.append(ch)
        elif depth == 0 and ch in (" ", "\t", ","):
            tok = "".join(cur).strip()
            if tok:
                out.append(tok)
            cur = []
        else:
            cur.append(ch)
    tok = "".join(cur).strip()
    if tok:
        out.append(tok)
    return out


def run_ripgrep(
    args: list[str],
    target: str,
    *,
    cwd: str | None = None,
    timeout_seconds: float | None = None,
    max_lines: int = 50_000,
) -> RipgrepResult | None:
    """Run `rg` streaming stdout incrementally; kills process cleanly on timeout and returns partial lines."""
    rg = find_ripgrep()
    if not rg:
        return None

    timeout = get_search_timeout_seconds(timeout_seconds)
    cmd = [rg, "--no-config", *args, target]
    kwargs: dict[str, object] = {
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "cwd": cwd,
    }
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)

    try:
        proc = subprocess.Popen(cmd, **kwargs)  # type: ignore[arg-type]
    except OSError:
        return None

    lines: list[str] = []
    err_chunks: list[bytes] = []
    total_bytes = 0

    def _read_stdout() -> None:
        nonlocal total_bytes
        assert proc.stdout is not None
        try:
            for raw_line in proc.stdout:
                total_bytes += len(raw_line)
                if total_bytes > MAX_STREAM_BYTES or len(lines) >= max_lines:
                    try:
                        proc.kill()
                    except OSError:
                        pass
                    break
                lines.append(raw_line.decode("utf-8", errors="replace").rstrip("\r\n"))
        except Exception:
            pass

    def _read_stderr() -> None:
        assert proc.stderr is not None
        try:
            data = proc.stderr.read(8192)
            if data:
                err_chunks.append(data)
        except Exception:
            pass

    t_out = threading.Thread(target=_read_stdout, daemon=True)
    t_err = threading.Thread(target=_read_stderr, daemon=True)
    t_out.start()
    t_err.start()

    timed_out = False
    try:
        rc = proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        rc = -1
        try:
            proc.kill()
        except OSError:
            pass
        try:
            proc.wait(timeout=2.0)
        except Exception:
            pass

    t_out.join(timeout=1.5)
    t_err.join(timeout=0.5)
    stderr_text = b"".join(err_chunks).decode("utf-8", errors="replace").strip()
    return RipgrepResult(lines=lines, stderr=stderr_text, returncode=rc, timed_out=timed_out)
