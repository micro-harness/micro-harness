# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/tools/tool_search.py - Deferred tool search & activation.

"""Deferred tool discovery and activation."""

from __future__ import annotations

import json
from typing import Any

from ..base import ToolSpec
from ..registry import ToolRegistry


def make_tool_search_tool(registry: ToolRegistry) -> ToolSpec:
    """Expose `tool_search` to discover and activate deferred tools on demand."""

    def _serialize_schemas(names: list[str]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for n in names:
            spec = registry.get(n)
            if spec is not None:
                out.append(
                    {
                        "name": spec.name,
                        "description": spec.description,
                        "parameters": spec.parameters,
                    }
                )
        return out

    def tool_search(query: str = "", limit: int = 8, max_results: int | None = None) -> str:
        """Search deferred tools by `select:a,b`, `+required keyword`, or keywords and activate matching tools."""
        q = (query or "").strip()
        cap = max(1, min(int(max_results if max_results is not None else limit), 20))
        if q.startswith("select:"):
            names = [n.strip() for n in q[len("select:") :].split(",") if n.strip()]
            activated = registry.activate_deferred(names)
            return json.dumps(
                {
                    "matches": activated,
                    "activated": activated,
                    "schemas": _serialize_schemas(activated),
                    "query": q,
                }
            )

        # Support `+required term` filtering from ToolSearchTool.ts
        required_terms = [t[1:].lower() for t in q.split() if t.startswith("+") and len(t) > 1]
        clean_q = " ".join(t[1:] if t.startswith("+") else t for t in q.split())
        matches = registry.search_deferred(clean_q, limit=cap * 3 if required_terms else cap)
        if required_terms:
            matches = [
                m
                for m in matches
                if all(rt in f"{m.name} {m.description}".lower() for rt in required_terms)
            ][:cap]
        if not matches:
            return json.dumps({"matches": [], "activated": [], "schemas": [], "query": q})
        activated = registry.activate_deferred([m.name for m in matches])
        return json.dumps(
            {
                "matches": [{"name": m.name, "description": m.description[:140]} for m in matches],
                "activated": activated,
                "schemas": _serialize_schemas(activated),
                "query": q,
            }
        )

    return ToolSpec(
        name="tool_search",
        fn=tool_search,
        description=(
            "Fetches full schema definitions for deferred tools so they can be called.\n\n"
            "Deferred tools appear by name in a `<system-reminder>` message. Until fetched, only the name is known. "
            "Once activated via this tool, the tool's full parameter schema is returned and it is immediately callable on the next step.\n\n"
            "Query forms:\n"
            '- "select:browser,lsp" - fetch these exact tools by name\n'
            '- "notebook jupyter" - keyword search, up to limit best matches'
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
