# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/tools/browser.py - Backwards-compatible facade for BrowserTool/.

"""Backwards-compatible re-export of `harness.tools.BrowserTool`."""

from .BrowserTool.tool import (
    _BrowserSession,
    _CDPWebSocket,
    _pick_free_port,
    find_browser_binary,
    get_shared_browser_session,
    make_browser_tools,
)

__all__ = [
    "_BrowserSession",
    "_CDPWebSocket",
    "_pick_free_port",
    "find_browser_binary",
    "get_shared_browser_session",
    "make_browser_tools",
]
