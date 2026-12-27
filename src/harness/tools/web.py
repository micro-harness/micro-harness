# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/tools/web.py - Backwards-compatible facade for WebTools/.

"""Backwards-compatible re-export of `harness.tools.WebTools`."""

from .WebTools.tool import (
    _DDGParser,
    _MarkdownExtractor,
    html_to_text,
    make_builtin_web_search_tool,
    make_web_fetch_tool,
    make_web_search_tool,
    validate_public_url,
)

__all__ = [
    "_DDGParser",
    "_MarkdownExtractor",
    "html_to_text",
    "make_builtin_web_search_tool",
    "make_web_fetch_tool",
    "make_web_search_tool",
    "validate_public_url",
]
