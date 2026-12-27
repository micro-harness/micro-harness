# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/tools/tool_search.py - Backwards-compatible facade for ToolSearchTool/.

"""Backwards-compatible re-export of `harness.tools.ToolSearchTool`."""

from .ToolSearchTool.tool import (
    make_tool_search_tool,
)

__all__ = [
    "make_tool_search_tool",
]
