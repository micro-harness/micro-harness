# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/tools/shell.py - Backwards-compatible facade for BashTool/.

"""Backwards-compatible re-export of `harness.tools.BashTool`."""

from .BashTool.tool import (
    _head_tail,
    _normalize_ps_command,
    _split_unquoted_and,
    _stderr_hint,
    find_git_bash,
    interpret_command_result,
    make_shell_tool,
    make_shell_tools,
)

__all__ = [
    "_head_tail",
    "_normalize_ps_command",
    "_split_unquoted_and",
    "_stderr_hint",
    "find_git_bash",
    "interpret_command_result",
    "make_shell_tool",
    "make_shell_tools",
]
