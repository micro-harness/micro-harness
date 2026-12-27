# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/tools/GlobTool/tool.py - GlobTool (`glob_files`) powered by ripgrep `--files` with 20s timeout + partial results.

"""Fast mtime-sorted file pattern matching tool (`glob_files`) with ripgrep acceleration and 20s timeout."""

from __future__ import annotations

import fnmatch
import os
import pathlib
import time

from ..base import ToolSpec
from ..shared.fs_helpers import _SKIP_DIRS, _resolve
from ..shared.ripgrep import (
    VCS_EXCLUDES,
    WINDOWS_SYSTEM_SKIP_DIRS,
    get_search_timeout_seconds,
    run_ripgrep,
    split_glob_patterns,
)

_TIMEOUT_PARTIAL_HEADER = (
    "The search stopped before it finished, most likely at its time limit, so these results are incomplete: "
    "more matches may exist. Search a more specific path or pattern.\n\n"
)


def make_glob_tool(workspace_root: pathlib.Path) -> ToolSpec:
    root = workspace_root.resolve()

    def glob_files(pattern: str = "*", max_results: int = 250, path: str = "") -> str:
        """Find files under workspace (or optional `path`) matching glob `pattern`, sorted newest-modified first."""
        search_root = _resolve(root, path) if path and path.strip() else root
        if not search_root.exists():
            return f"ERROR: Directory does not exist: {path}. Current working directory: {root}"
        if not search_root.is_dir():
            return f"ERROR: Path is not a directory: {path}"

        cap = max(1, min(max_results, 1000))
        timeout_s = get_search_timeout_seconds()

        # Fast path: native `rg --files`
        rg_args: list[str] = ["--files", "--hidden"]
        for ex in VCS_EXCLUDES:
            rg_args.extend(["--glob", ex])
        for gp in split_glob_patterns(pattern or "*"):
            if gp and gp != "*":
                rg_args.extend(["--glob", gp])

        rg_res = run_ripgrep(
            rg_args,
            target=".",
            cwd=str(search_root),
            timeout_seconds=timeout_s,
            max_lines=max(cap * 4, 2000),
        )

        if rg_res is not None:
            if rg_res.timed_out and not rg_res.lines:
                return (
                    f"Ripgrep search timed out after {int(timeout_s)} seconds. "
                    "The search may have matched files but did not complete in time. "
                    "Try searching a more specific path or pattern."
                )
            matches: list[tuple[float, str]] = []
            for raw_rel in rg_res.lines:
                rel = raw_rel[2:] if raw_rel.startswith(("./", ".\\")) else raw_rel
                rel_posix = rel.replace("\\", "/")
                fpath = search_root / rel
                try:
                    mtime = fpath.stat().st_mtime
                except OSError:
                    mtime = 0.0
                matches.append((mtime, rel_posix))
            if not matches:
                return "(no matches)"
            matches.sort(key=lambda item: item[0], reverse=True)
            truncated = len(matches) > cap
            shown = [rel for _, rel in matches[:cap]]
            if truncated:
                shown.append("(Results are truncated. Consider using a more specific path or pattern.)")
            body = "\n".join(shown)
            return (_TIMEOUT_PARTIAL_HEADER + body) if rg_res.timed_out else body

        # Pure-Python fallback with 20s deadline + Windows system dir skip
        deadline = time.monotonic() + timeout_s
        timed_out = False
        raw_globs = split_glob_patterns(pattern or "*")
        inc_globs = [g for g in raw_globs if not g.startswith("!")] or ["*"]
        exc_globs = [g[1:] for g in raw_globs if g.startswith("!") and len(g) > 1]

        matches = []
        for dirpath, dirnames, filenames in os.walk(search_root):
            if time.monotonic() >= deadline:
                timed_out = True
                break
            dirnames[:] = [
                d
                for d in dirnames
                if d not in _SKIP_DIRS and (os.name != "nt" or d not in WINDOWS_SYSTEM_SKIP_DIRS)
            ]
            base = pathlib.Path(dirpath)
            for fname in filenames:
                if time.monotonic() >= deadline:
                    timed_out = True
                    break
                fpath = base / fname
                rel = fpath.relative_to(search_root).as_posix()
                if inc_globs and not any(fnmatch.fnmatch(rel, g) or fnmatch.fnmatch(fname, g) for g in inc_globs):
                    continue
                if exc_globs and any(fnmatch.fnmatch(rel, g) or fnmatch.fnmatch(fname, g) for g in exc_globs):
                    continue
                try:
                    mtime = fpath.stat().st_mtime
                except OSError:
                    mtime = 0.0
                matches.append((mtime, rel))
            if timed_out:
                break

        if timed_out and not matches:
            return (
                f"Ripgrep search timed out after {int(timeout_s)} seconds. "
                "The search may have matched files but did not complete in time. "
                "Try searching a more specific path or pattern."
            )
        if not matches:
            return "(no matches)"
        matches.sort(key=lambda item: item[0], reverse=True)
        truncated = len(matches) > cap
        shown = [rel for _, rel in matches[:cap]]
        if truncated:
            shown.append("(Results are truncated. Consider using a more specific path or pattern.)")
        body = "\n".join(shown)
        return (_TIMEOUT_PARTIAL_HEADER + body) if timed_out else body

    return ToolSpec(
        name="glob_files",
        fn=glob_files,
        description=(
            'Fast ripgrep-backed file pattern matching (20s timeout with partial results). '
            'Supports glob patterns like "**/*.js", "**/.env*", `.{bashrc,zshrc,env}`, and `!**/node_modules/**`.'
        ),
        parameters={
            "type": "object",
            "properties": {
                "pattern": {"type": "string"},
                "path": {"type": "string"},
                "max_results": {"type": "integer"},
            },
            "required": [],
        },
        access="read",
        timeout_seconds=30.0,
    )
