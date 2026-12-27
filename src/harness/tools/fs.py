# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/tools/fs.py - Composed filesystem tools facade (delegating to FileReadTool, FileWriteTool, FileEditTool, GlobTool, GrepTool, WorktreeTool).

"""Built-in coding filesystem tools governed by PermissionPolicy.

Individual tool implementations live in their dedicated folders:
- `FileReadTool/` (`read_file`, `read_files`, `code_outline`)
- `FileWriteTool/` (`write_file`)
- `FileEditTool/` (`edit_file`, `multi_edit`, `apply_patch`)
- `GlobTool/` (`glob_files`)
- `GrepTool/` (`grep_text`)
- `WorktreeTool/` (`create_worktree`)
"""

from __future__ import annotations

import pathlib

from .FileEditTool import make_file_edit_tools
from .FileReadTool import make_file_read_tools
from .FileWriteTool import make_file_write_tools
from .GlobTool import make_glob_tool
from .GrepTool import make_grep_tool
from .WorktreeTool import make_create_worktree_tool
from .base import ToolSpec
from .shared.fs_helpers import (
    FileReadTracker,
    _PUNCT_TRANS,
    _SKIP_DIRS,
    _apply_edit,
    _check_syntax,
    _closest_snippet,
    _normalize_msys_path,
    _resolve,
    _run_verify,
    _seek_line_sequence,
)


def make_fs_tools(workspace_root: pathlib.Path) -> tuple[ToolSpec, ...]:
    """Build the full filesystem tool suite with shared staleness tracking."""
    tracker = FileReadTracker()
    read_file, read_files, code_outline = make_file_read_tools(workspace_root, tracker=tracker)
    (write_file,) = make_file_write_tools(workspace_root, tracker=tracker)
    edit_file, multi_edit, apply_patch = make_file_edit_tools(workspace_root, tracker=tracker)
    glob_files = make_glob_tool(workspace_root)
    grep_text = make_grep_tool(workspace_root)
    create_worktree = make_create_worktree_tool(workspace_root)
    return (
        read_file,
        read_files,
        write_file,
        edit_file,
        multi_edit,
        glob_files,
        grep_text,
        code_outline,
        apply_patch,
        create_worktree,
    )


__all__ = [
    "FileReadTracker",
    "_PUNCT_TRANS",
    "_SKIP_DIRS",
    "_apply_edit",
    "_check_syntax",
    "_closest_snippet",
    "_normalize_msys_path",
    "_resolve",
    "_run_verify",
    "_seek_line_sequence",
    "make_fs_tools",
]
