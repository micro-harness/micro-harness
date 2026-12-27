# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/tools/lsp.py - Backwards-compatible facade for LSPTool/.

"""Backwards-compatible re-export of `harness.tools.LSPTool`."""

from .LSPTool.tool import (
    make_lsp_tools,
)

__all__ = [
    "make_lsp_tools",
]
