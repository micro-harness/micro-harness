# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/tools/FileEditTool/tool.py - FileEditTool (`edit_file`, `multi_edit`, `apply_patch`).

"""Exact + 4-pass fuzzy file editing tools (`edit_file`, `multi_edit`, `apply_patch`)."""

from __future__ import annotations

import pathlib
import re
from typing import Any

from ..base import ToolSpec
from ..shared.fs_helpers import (
    FileReadTracker,
    _apply_edit,
    _check_syntax,
    _resolve,
    _run_verify,
    _seek_line_sequence,
)


def make_file_edit_tools(
    workspace_root: pathlib.Path,
    *,
    tracker: FileReadTracker | None = None,
) -> tuple[ToolSpec, ...]:
    root = workspace_root.resolve()
    read_tracker = tracker if tracker is not None else FileReadTracker()

    def edit_file(
        path: str,
        target: str,
        replacement: str,
        verify_cmd: str = "",
        replace_all: bool = False,
    ) -> str:
        """Replace `target` with `replacement` in `path` (4-pass fuzzy match + syntax + optional verify_cmd)."""
        fpath = _resolve(root, path)
        if not fpath.is_file():
            raise FileNotFoundError(f"File not found: {path}")
        read_tracker.check_not_stale(fpath)
        if replace_all:
            raw = fpath.read_text(encoding="utf-8", errors="replace")
            count = raw.count(target)
            if count == 0:
                raise ValueError(f"Target substring not found in {fpath}")
            updated = raw.replace(target, replacement)
            fpath.write_text(updated, encoding="utf-8")
            read_tracker.record(fpath)
            syntax = _check_syntax(fpath, updated)
            verify = _run_verify(root, verify_cmd) if not syntax else ""
            return f"Replaced {count} occurrences in {fpath}{syntax}{verify} (file state is current in your context; no need to read_file back)"
        ctx, syntax = _apply_edit(fpath, target, replacement)
        read_tracker.record(fpath)
        verify = _run_verify(root, verify_cmd) if not syntax else ""
        return f"Replaced 1 occurrence in {fpath}\n{ctx}{syntax}{verify}\n(file state is current in your context; no need to read_file back)"

    def multi_edit(edits: list[dict[str, str]], verify_cmd: str = "") -> str:
        """Apply multiple {path, target, replacement} edits in one tool call (+ optional verify_cmd)."""
        reports: list[str] = []
        any_syntax = False
        for item in edits[:20]:
            p = str(item.get("path", ""))
            tgt = str(item.get("target", ""))
            rep = str(item.get("replacement", ""))
            fpath = _resolve(root, p)
            if not fpath.is_file():
                raise FileNotFoundError(f"File not found: {p}")
            ctx, syntax = _apply_edit(fpath, tgt, rep)
            if syntax:
                any_syntax = True
            reports.append(f"Edited {p}:\n{ctx}{syntax}")
        verify = _run_verify(root, verify_cmd) if (verify_cmd and not any_syntax) else ""
        return "\n\n".join(reports) + verify + "\n(file state is current in your context; no need to read_file back)"

    def apply_patch(path: str, diff_text: str, verify_cmd: str = "") -> str:
        """Apply a multi-hunk unified diff (`@@ -old +new @@`) to `path` atomically (+ optional verify_cmd)."""
        fpath = _resolve(root, path)
        if not fpath.is_file():
            raise FileNotFoundError(f"File not found: {path}")
        orig_text = fpath.read_text(encoding="utf-8", errors="replace")
        trailing_nl = orig_text.endswith("\n")
        lines = orig_text.splitlines()

        hunk_re = re.compile(r"^@@\s+-(\d+)(?:,\d+)?\s+\+(\d+)(?:,\d+)?\s+@@")
        diff_lines = diff_text.splitlines()
        hunks: list[tuple[int, list[str], list[str]]] = []
        i = 0
        while i < len(diff_lines):
            ln = diff_lines[i]
            m = hunk_re.match(ln)
            if not m:
                i += 1
                continue
            start_hint = max(0, int(m.group(1)) - 1)
            old_block: list[str] = []
            new_block: list[str] = []
            i += 1
            while i < len(diff_lines) and not diff_lines[i].startswith("@@"):
                dl = diff_lines[i]
                if dl.startswith("\\ No newline"):
                    i += 1
                    continue
                if dl.startswith("-"):
                    old_block.append(dl[1:])
                elif dl.startswith("+"):
                    new_block.append(dl[1:])
                elif dl.startswith(" "):
                    old_block.append(dl[1:])
                    new_block.append(dl[1:])
                else:
                    old_block.append(dl)
                    new_block.append(dl)
                i += 1
            hunks.append((start_hint, old_block, new_block))

        if not hunks:
            raise ValueError("No valid @@ hunk headers found in diff_text.")

        applied = 0
        for start_hint, old_block, new_block in hunks:
            span = _seek_line_sequence(lines, old_block)
            if span is None:
                raise ValueError(f"Hunk failed to match at line {start_hint + 1}: {old_block[:2]}")
            s_idx, e_idx = span
            lines = lines[:s_idx] + new_block + lines[e_idx:]
            applied += 1

        updated = "\n".join(lines) + ("\n" if trailing_nl or (lines and orig_text == "") else "")
        fpath.write_text(updated, encoding="utf-8")
        syntax = _check_syntax(fpath, updated)
        verify = _run_verify(root, verify_cmd) if (verify_cmd and not syntax) else ""
        return f"Applied {applied} hunk(s) to {fpath}{syntax}{verify} (file state is current in your context; no need to read_file back)"

    def _schema(props: dict[str, Any], req: list[str]) -> dict[str, Any]:
        return {"type": "object", "properties": props, "required": req}

    return (
        ToolSpec(
            name="edit_file",
            fn=edit_file,
            description=(
                "Performs exact string replacement in a file (with 4-pass fuzzy fallback, syntax check, and optional verify_cmd).\n\n"
                "- Read the file in this conversation before editing.\n"
                "- `target` must match the file accurately, including indentation, and be unique."
            ),
            parameters=_schema(
                {
                    "path": {"type": "string"},
                    "target": {"type": "string"},
                    "replacement": {"type": "string"},
                    "verify_cmd": {"type": "string"},
                    "replace_all": {"type": "boolean"},
                },
                ["path", "target", "replacement"],
            ),
            access="write",
        ),
        ToolSpec(
            name="multi_edit",
            fn=multi_edit,
            description="Apply multiple {path, target, replacement} edits across files in one call (+ optional verify_cmd).",
            parameters=_schema(
                {
                    "edits": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "path": {"type": "string"},
                                "target": {"type": "string"},
                                "replacement": {"type": "string"},
                            },
                            "required": ["path", "target", "replacement"],
                        },
                    },
                    "verify_cmd": {"type": "string"},
                },
                ["edits"],
            ),
            access="write",
        ),
        ToolSpec(
            name="apply_patch",
            fn=apply_patch,
            description="Apply a multi-hunk unified diff (@@ ... @@) to a file in 1 call (+ optional verify_cmd).",
            parameters=_schema(
                {
                    "path": {"type": "string"},
                    "diff_text": {"type": "string"},
                    "verify_cmd": {"type": "string"},
                },
                ["path", "diff_text"],
            ),
            access="write",
        ),
    )
