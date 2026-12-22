# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/tools/fs.py - Built-in coding filesystem tools governed by PermissionPolicy.

"""Built-in coding filesystem tools governed by PermissionPolicy.

Provides:
- `read_file`  (access="read", line-ranged, bounded output)
- `write_file` (access="write", creates parent dirs)
- `edit_file`  (access="write", exact target/replacement patch)
- `glob_files` (access="read", capped result count)
- `grep_text`  (access="read", regex search across files, capped matches)
"""

from __future__ import annotations

import fnmatch
import os
import pathlib
import re
from typing import Any

from .base import ToolSpec

_SKIP_DIRS = {".git", "__pycache__", "node_modules", ".venv", "venv", ".pytest_cache"}


def _resolve(root: pathlib.Path, raw_path: str) -> pathlib.Path:
    p = pathlib.Path(raw_path)
    return p.resolve() if p.is_absolute() else (root / p).resolve()


def make_fs_tools(workspace_root: pathlib.Path) -> tuple[ToolSpec, ...]:
    root = workspace_root.resolve()

    def read_file(path: str, start_line: int = 1, end_line: int = 250) -> str:
        """Read a UTF-8 text file with 1-indexed inclusive line numbers."""
        target = _resolve(root, path)
        if not target.is_file():
            raise FileNotFoundError(f"File not found: {path}")
        lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
        s = max(1, start_line) - 1
        e = min(len(lines), max(s + 1, end_line))
        numbered = [f"{i + 1}: {lines[i]}" for i in range(s, e)]
        return "\n".join(numbered)

    def write_file(path: str, content: str) -> str:
        """Write UTF-8 text to `path`, creating parent directories as needed."""
        target = _resolve(root, path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return f"Wrote {len(content.encode('utf-8'))} bytes to {target}"

    def edit_file(path: str, target: str, replacement: str) -> str:
        """Replace exact `target` substring with `replacement` in `path`."""
        fpath = _resolve(root, path)
        if not fpath.is_file():
            raise FileNotFoundError(f"File not found: {path}")
        text = fpath.read_text(encoding="utf-8")
        count = text.count(target)
        if count == 0:
            raise ValueError(f"Target substring not found in {path}")
        updated = text.replace(target, replacement, 1)
        fpath.write_text(updated, encoding="utf-8")
        return f"Replaced 1 occurrence in {fpath}"

    def glob_files(pattern: str = "*", max_results: int = 100) -> str:
        """Find files under workspace matching glob `pattern`."""
        matches: list[str] = []
        cap = max(1, min(max_results, 500))
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in _SKIP_DIRS]
            base = pathlib.Path(dirpath)
            for fname in filenames:
                rel = (base / fname).relative_to(root).as_posix()
                if fnmatch.fnmatch(rel, pattern) or fnmatch.fnmatch(fname, pattern):
                    matches.append(rel)
                    if len(matches) >= cap:
                        return "\n".join(matches) + f"\n... [capped at {cap}]"
        return "\n".join(matches) if matches else "(no matches)"

    def grep_text(pattern: str, glob: str = "*", max_matches: int = 50) -> str:
        """Search workspace files with regex `pattern`."""
        regex = re.compile(pattern)
        hits: list[str] = []
        cap = max(1, min(max_matches, 200))
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in _SKIP_DIRS]
            base = pathlib.Path(dirpath)
            for fname in filenames:
                rel = (base / fname).relative_to(root).as_posix()
                if glob != "*" and not (fnmatch.fnmatch(rel, glob) or fnmatch.fnmatch(fname, glob)):
                    continue
                fpath = base / fname
                try:
                    if fpath.stat().st_size > 1_000_000:
                        continue
                    text = fpath.read_text(encoding="utf-8", errors="ignore")
                except OSError:
                    continue
                for idx, line in enumerate(text.splitlines(), 1):
                    if regex.search(line):
                        hits.append(f"{rel}:{idx}: {line[:180]}")
                        if len(hits) >= cap:
                            return "\n".join(hits) + f"\n... [capped at {cap}]"
        return "\n".join(hits) if hits else "(no matches)"

    def _schema(props: dict[str, Any], req: list[str]) -> dict[str, Any]:
        return {"type": "object", "properties": props, "required": req}

    return (
        ToolSpec(
            name="read_file",
            fn=read_file,
            description="Read a UTF-8 file with line numbers.",
            parameters=_schema(
                {"path": {"type": "string"}, "start_line": {"type": "integer"}, "end_line": {"type": "integer"}},
                ["path"],
            ),
            access="read",
        ),
        ToolSpec(
            name="write_file",
            fn=write_file,
            description="Write UTF-8 content to a file path.",
            parameters=_schema({"path": {"type": "string"}, "content": {"type": "string"}}, ["path", "content"]),
            access="write",
        ),
        ToolSpec(
            name="edit_file",
            fn=edit_file,
            description="Replace an exact substring in a file.",
            parameters=_schema(
                {"path": {"type": "string"}, "target": {"type": "string"}, "replacement": {"type": "string"}},
                ["path", "target", "replacement"],
            ),
            access="write",
        ),
        ToolSpec(
            name="glob_files",
            fn=glob_files,
            description="List files matching a glob pattern inside the workspace.",
            parameters=_schema({"pattern": {"type": "string"}, "max_results": {"type": "integer"}}, []),
            access="read",
        ),
        ToolSpec(
            name="grep_text",
            fn=grep_text,
            description="Search files in the workspace using a regex pattern.",
            parameters=_schema(
                {"pattern": {"type": "string"}, "glob": {"type": "string"}, "max_matches": {"type": "integer"}},
                ["pattern"],
            ),
            access="read",
        ),
    )
