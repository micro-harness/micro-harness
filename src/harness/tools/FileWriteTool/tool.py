# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/tools/FileWriteTool/tool.py - FileWriteTool (`write_file`).

"""File creation / full-replacement tool (`write_file`)."""

from __future__ import annotations

import pathlib

from ..base import ToolSpec
from ..shared.fs_helpers import FileReadTracker, _check_syntax, _resolve, _run_verify


def make_file_write_tools(
    workspace_root: pathlib.Path,
    *,
    tracker: FileReadTracker | None = None,
) -> tuple[ToolSpec, ...]:
    root = workspace_root.resolve()
    read_tracker = tracker if tracker is not None else FileReadTracker()

    def write_file(path: str, content: str, verify_cmd: str = "") -> str:
        """Write UTF-8 text to `path`, run syntax check, and optionally run `verify_cmd`."""
        target = _resolve(root, path)
        read_tracker.check_not_stale(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        read_tracker.record(target)
        syntax = _check_syntax(target, content)
        verify = _run_verify(root, verify_cmd) if not syntax else ""
        return f"Wrote {len(content.encode('utf-8'))} bytes to {target}{syntax}{verify} (file state is current in your context; no need to read_file back)"

    return (
        ToolSpec(
            name="write_file",
            fn=write_file,
            description=(
                "Writes a file to the local filesystem, overwriting if one exists (with syntax check and optional verify_cmd).\n\n"
                "When to use: creating a new file, or fully replacing one you've already read. For partial changes, use `edit_file` instead."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "content": {"type": "string"},
                    "verify_cmd": {"type": "string"},
                },
                "required": ["path", "content"],
            },
            access="write",
        ),
    )
