# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/tools/registry.py - Scoped O(1) ToolRegistry with disposer unregister and waterfall execution.

"""Scoped O(1) ToolRegistry with disposer unregister and waterfall execution."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
import inspect
from typing import Any

from ..core.plugins import PluginHost
from ..core.types import ToolCall, ToolResult
from .base import ToolSpec, tool as make_tool
from .spill import SpillStore


class ToolRegistry:
    """Stores ToolSpecs in an O(1) dict with reversible disposer registration."""

    __slots__ = ("_tools", "_schemas_cache")

    def __init__(self) -> None:
        self._tools: dict[str, ToolSpec] = {}
        self._schemas_cache: list[dict[str, Any]] | None = None

    def register(self, spec: ToolSpec | Callable[..., Any]) -> Callable[[], None]:
        ts = spec if isinstance(spec, ToolSpec) else make_tool(spec)
        self._tools[ts.name] = ts
        self._schemas_cache = None

        def _dispose() -> None:
            if self._tools.get(ts.name) is ts:
                del self._tools[ts.name]
                self._schemas_cache = None

        return _dispose

    def get(self, name: str) -> ToolSpec | None:
        return self._tools.get(name)

    def get_access(self, name: str) -> str:
        spec = self._tools.get(name)
        return spec.access if spec is not None else "read"

    def schemas(self) -> list[dict[str, Any]]:
        if self._schemas_cache is None:
            self._schemas_cache = [spec.to_openai_schema() for spec in self._tools.values()]
        return list(self._schemas_cache)

    async def execute(
        self,
        call: ToolCall,
        *,
        plugins: PluginHost | None = None,
        spill: SpillStore | None = None,
        permission_policy: Any = None,
    ) -> ToolResult:
        async def _terminal(tc: ToolCall) -> ToolResult:
            spec = self._tools.get(tc.name)
            if spec is None:
                return ToolResult(call_id=tc.id, name=tc.name, content="", ok=False, error=f"Unknown tool: {tc.name}")
            if spec.permission == "deny":
                return ToolResult(call_id=tc.id, name=tc.name, content="", ok=False, error=f"Permission denied for tool: {tc.name}")
            if permission_policy is not None:
                from ..core.permissions import extract_paths

                allowed, reason = permission_policy.check_access(
                    access=spec.access,
                    paths=extract_paths(tc.arguments),
                )
                if not allowed:
                    return ToolResult(call_id=tc.id, name=tc.name, content="", ok=False, error=reason)
            try:
                res = spec.fn(**tc.arguments)
                if inspect.isawaitable(res):
                    res = await asyncio.wait_for(res, timeout=spec.timeout_seconds)
                text = res if isinstance(res, str) else str(res)
                spill_ref = None
                truncated = False
                if spill is not None:
                    text, spill_ref, truncated = spill.maybe_spill(text, label=tc.name)
                return ToolResult(
                    call_id=tc.id,
                    name=tc.name,
                    content=text,
                    ok=True,
                    spill_ref=spill_ref,
                    truncated=truncated,
                )
            except TimeoutError:
                return ToolResult(
                    call_id=tc.id,
                    name=tc.name,
                    content="",
                    ok=False,
                    error=f"Tool {tc.name!r} timed out after {spec.timeout_seconds}s",
                )
            except Exception as exc:
                return ToolResult(call_id=tc.id, name=tc.name, content="", ok=False, error=str(exc))

        if plugins is None:
            return await _terminal(call)

        return await plugins.run_waterfall("tools/execute", call, _terminal)
