# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/tools/memory_tools.py - Backwards-compatible facade for MemoryTool/.

"""Backwards-compatible re-export of `harness.tools.MemoryTool`."""

from .MemoryTool.tool import (
    MAX_ENTRYPOINT_BYTES,
    MAX_ENTRYPOINT_LINES,
    MAX_MEMORY_BYTES,
    MEMORY_TYPES,
    load_auto_memory_context,
    make_memory_tools,
    truncate_entrypoint_content,
)

__all__ = [
    "MAX_ENTRYPOINT_BYTES",
    "MAX_ENTRYPOINT_LINES",
    "MAX_MEMORY_BYTES",
    "MEMORY_TYPES",
    "load_auto_memory_context",
    "make_memory_tools",
    "truncate_entrypoint_content",
]
