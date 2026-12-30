# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/tools/shared/fs_helpers.py - Shared filesystem path, fuzzy edit, syntax check, and staleness helpers.

"""Shared helpers for FileReadTool, FileWriteTool, FileEditTool, GlobTool, and GrepTool."""

from __future__ import annotations

import ast
import difflib
import json
import os
import pathlib
import re
import shutil
import subprocess

from ...core.paths import IGNORED_DATA_DIRS

_SKIP_DIRS = {
    ".git",
    "__pycache__",
    "node_modules",
    ".venv",
    "venv",
    ".pytest_cache",
    "dist",
    "build",
    "jobs",
    *IGNORED_DATA_DIRS,
}

_PUNCT_TRANS = str.maketrans(
    {
        "\u2010": "-",
        "\u2011": "-",
        "\u2012": "-",
        "\u2013": "-",
        "\u2014": "-",
        "\u2015": "-",
        "\u2212": "-",
        "\u2018": "'",
        "\u2019": "'",
        "\u201a": "'",
        "\u201b": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u201e": '"',
        "\u201f": '"',
        "\u00a0": " ",
        "\u2002": " ",
        "\u2003": " ",
        "\u2009": " ",
        "\u202f": " ",
        "\u3000": " ",
    }
)


class FileReadTracker:
    """Tracks last-read mtime per resolved path to guard against stale overwrites/edits."""

    def __init__(self) -> None:
        self._mtime_ns: dict[str, int] = {}

    def record(self, fpath: pathlib.Path) -> None:
        try:
            self._mtime_ns[str(fpath.resolve())] = fpath.stat().st_mtime_ns
        except OSError:
            pass

    def check_not_stale(self, fpath: pathlib.Path) -> None:
        key = str(fpath.resolve())
        prev = self._mtime_ns.get(key)
        if prev is None or not fpath.is_file():
            return
        try:
            cur = fpath.stat().st_mtime_ns
        except OSError:
            return
        if cur != prev:
            raise ValueError(
                f"File has been modified externally since it was last read: {fpath}. "
                "Call `read_file` again before editing."
            )


def _normalize_msys_path(raw_path: str) -> str:
    """Convert Git Bash / MSYS paths like `/c/Users/...` to `C:\\Users\\...` on Windows."""
    if os.name == "nt" and raw_path:
        m = re.match(r"^/([a-zA-Z])(?:/(.*))?$", raw_path.strip())
        if m:
            drive = m.group(1).upper()
            rest = (m.group(2) or "").replace("/", "\\")
            return f"{drive}:\\{rest}"
    return raw_path


def _resolve(root: pathlib.Path, raw_path: str) -> pathlib.Path:
    p = pathlib.Path(_normalize_msys_path(raw_path))
    return p.resolve() if p.is_absolute() else (root / p).resolve()


def _seek_line_sequence(lines: list[str], pattern: list[str]) -> tuple[int, int] | None:
    """4-pass progressive line matcher: exact -> rstrip -> strip -> Unicode-normalized."""
    n = len(pattern)
    if n == 0 or n > len(lines):
        return None
    limit = len(lines) - n + 1

    for i in range(limit):
        if lines[i : i + n] == pattern:
            return i, i + n
    pat_r = [p.rstrip() for p in pattern]
    for i in range(limit):
        if all(lines[i + k].rstrip() == pat_r[k] for k in range(n)):
            return i, i + n
    pat_s = [p.strip() for p in pattern]
    for i in range(limit):
        if all(lines[i + k].strip() == pat_s[k] for k in range(n)):
            return i, i + n
    pat_u = [p.strip().translate(_PUNCT_TRANS) for p in pattern]
    for i in range(limit):
        if all(lines[i + k].strip().translate(_PUNCT_TRANS) == pat_u[k] for k in range(n)):
            return i, i + n
    return None


def _closest_snippet(text: str, target: str) -> str:
    lines = text.splitlines()
    first = (target.splitlines() or [""])[0].strip()
    if not lines or not first:
        return ""
    best_idx = 0
    best_score = 0.0
    for i, line in enumerate(lines):
        score = difflib.SequenceMatcher(None, first, line.strip()).ratio()
        if score > best_score:
            best_score = score
            best_idx = i
    if best_score < 0.35:
        return ""
    lo = max(0, best_idx - 3)
    hi = min(len(lines), best_idx + 6)
    return "\nClosest lines:\n" + "\n".join(f"{j + 1}: {lines[j]}" for j in range(lo, hi))


def _check_syntax(fpath: pathlib.Path, content: str) -> str:
    suf = fpath.suffix.lower()
    if suf == ".py":
        try:
            ast.parse(content, filename=str(fpath))
        except SyntaxError as exc:
            return f"\n[syntax-error] {fpath.name}:{exc.lineno}:{exc.offset}: {exc.msg}"
    elif suf == ".json":
        try:
            json.loads(content)
        except json.JSONDecodeError as exc:
            return f"\n[syntax-error] {fpath.name}:{exc.lineno}:{exc.colno}: {exc.msg}"
    elif suf in (".js", ".mjs", ".cjs") and shutil.which("node"):
        from ...core.subproc import win_no_window_kwargs

        try:
            proc = subprocess.run(
                ["node", "--check", str(fpath)],
                capture_output=True,
                text=True,
                timeout=5.0,
                errors="replace",
                **win_no_window_kwargs(),
            )
            if proc.returncode != 0:
                err = (proc.stderr or proc.stdout).strip()[:300]
                return f"\n[syntax-error] {err}"
        except Exception:
            pass
    return ""


def _run_verify(root: pathlib.Path, verify_cmd: str) -> str:
    cmd = verify_cmd.strip()
    if not cmd:
        return ""
    argv = (
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", cmd]
        if os.name == "nt"
        else ["sh", "-c", cmd]
    )
    from ...core.subproc import win_no_window_kwargs

    try:
        proc = subprocess.run(
            argv,
            cwd=str(root),
            capture_output=True,
            text=True,
            timeout=30.0,
            errors="replace",
            **win_no_window_kwargs(),
        )
        out = "\n".join(p.rstrip() for p in (proc.stdout, proc.stderr) if p and p.strip())
        lines = out.splitlines()
        if len(lines) > 60:
            out = "\n".join(lines[:15] + [f"... [{len(lines) - 55} lines omitted] ..."] + lines[-40:])
        return f"\n[verify exit={proc.returncode}]\n{out}" if out else f"\n[verify exit={proc.returncode}]"
    except subprocess.TimeoutExpired:
        return "\n[verify exit=timeout(30s)]"


def _apply_edit(fpath: pathlib.Path, target: str, replacement: str) -> tuple[str, str]:
    if target == replacement:
        raise ValueError("No changes to make: target and replacement are exactly the same.")
    raw_bytes = fpath.read_bytes()
    eol = "\r\n" if b"\r\n" in raw_bytes else "\n"
    text = raw_bytes.decode("utf-8", errors="replace")
    if target in text:
        occ = text.count(target)
        if occ > 1:
            raise ValueError(
                f"Found {occ} matches of target string in {fpath}, but replace_all is false. "
                "Include more surrounding context to make target unique or set replace_all=true."
            )
        updated = text.replace(target, replacement, 1)
        idx = text.find(target)
        start_line = text[:idx].count("\n")
    else:
        lines = text.splitlines(keepends=True)
        pat_lines = target.splitlines()
        hit = _seek_line_sequence([l.rstrip("\r\n") for l in lines], pat_lines)
        if hit is None:
            hint = _closest_snippet(text, target)
            raise ValueError(f"Target substring not found in {fpath}.{hint}")
        s, e = hit
        rep_lines = replacement.splitlines(keepends=True)
        if replacement and not replacement.endswith(("\n", "\r")) and lines[e - 1].endswith("\n"):
            rep_lines[-1] = rep_lines[-1] + eol
        updated_lines = lines[:s] + rep_lines + lines[e:]
        updated = "".join(updated_lines)
        start_line = s

    fpath.write_bytes(updated.encode("utf-8"))
    u_lines = updated.splitlines()
    lo = max(0, start_line - 2)
    hi = min(len(u_lines), start_line + max(1, len(replacement.splitlines())) + 3)
    ctx = "\n".join(f"{j + 1}: {u_lines[j]}" for j in range(lo, hi))
    syntax = _check_syntax(fpath, updated)
    return ctx, syntax
