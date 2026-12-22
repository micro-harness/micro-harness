# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/streaming/__init__.py - SSE streaming package for Web UI and TUI backends.

"""SSE streaming package for Web UI and TUI backends."""

from .protocol import encode_comment, encode_sse, parse_sse_block
from .server import SSEServer

__all__ = ["SSEServer", "encode_comment", "encode_sse", "parse_sse_block"]
