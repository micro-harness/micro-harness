# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/tools/tool_search.py - Deferred tool search & activation.

"""Deferred tool discovery and activation."""

from __future__ import annotations

import json
from typing import Any

from .base import ToolSpec
from .registry import ToolRegistry


def make_tool_search_tool(registry: ToolRegistry) -> ToolSpec:
    """Expose `tool_search` to discover and activate deferred tools on demand."""

    def tool_search(query: str = "", limit: int = 8) -> str:
        """Search deferred tools by keyword and activate matching tools for the next step."""
        q = (query or "").strip()
        if q.startswith("select:"):
            names = [n.strip() for n in q[len("select:") :].split(",") if n.strip()]
            activated = registry.activate_deferred(names)
            return json.dumps({"activated": activated})
        matches = registry.search_deferred(q, limit=max(1, min(int(limit), 20)))
        if not matches:
            return json.dumps({"matches": [], "activated": []})
        activated = registry.activate_deferred([m.name for m in matches])
        return json.dumps(
            {
                "matches": [{"name": m.name, "description": m.description[:140]} for m in matches],
                "activated": activated,
            }
        )

    return ToolSpec(
        name="tool_search",
        fn=tool_search,
        description=(
            "Fetches full schema definitions for deferred tools so they can be called.\n\n"
            "Deferred tools appear by name in a `<system-reminder>` message. Until fetched, only the name is known. "
            "Once activated via this tool, the tool is callable on the next step.\n\n"
            "Query forms:\n"
            '- "select:web_fetch,browser" — fetch these exact tools by name\n'
            '- "notebook jupyter" — keyword search, up to limit best matches'
        ),
        parameters={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Keyword query or `select:tool1,tool2`."},
                "limit": {"type": "integer", "description": "Maximum tools to activate (default 8)."},
            },
            "required": ["query"],
        },
        access="read",
    )
