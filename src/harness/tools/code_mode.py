# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/tools/code_mode.py - Backwards-compatible facade for CodeModeTool/.

"""Backwards-compatible re-export of `harness.tools.CodeModeTool`."""

from .CodeModeTool.tool import (
    make_code_mode_tool,
)

__all__ = [
    "make_code_mode_tool",
]
