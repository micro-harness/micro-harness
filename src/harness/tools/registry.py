# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/tools/registry.py - Scoped O(1) ToolRegistry with disposer unregister and waterfall execution.

"""Scoped O(1) ToolRegistry with disposer unregister and waterfall execution."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
import inspect
import pathlib
from typing import Any

from ..core.plugins import PluginHost
from ..core.types import ToolCall, ToolResult
from .base import ToolSpec, tool as make_tool
from .spill import SpillStore


class ToolRegistry:
    """Stores ToolSpecs in an O(1) dict with reversible disposer registration."""

    __slots__ = ("_tools", "_schemas_cache", "_read_cache", "_activated_deferred", "_activated_order")

    def __init__(self) -> None:
        self._tools: dict[str, ToolSpec] = {}
        self._schemas_cache: list[dict[str, Any]] | None = None
        self._read_cache: dict[tuple[str, int, int], int] = {}
        self._activated_deferred: set[str] = set()
        self._activated_order: list[str] = []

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

    def is_concurrency_safe(self, name: str) -> bool:
        spec = self._tools.get(name)
        return spec.effective_concurrency_safe() if spec is not None else False

    def activate_deferred(self, names: list[str] | tuple[str, ...]) -> list[str]:
        """Activate deferred tools by name in append-only order for KV-cache stability."""
        activated: list[str] = []
        for n in names:
            if n in self._tools and n not in self._activated_deferred:
                self._activated_deferred.add(n)
                self._activated_order.append(n)
                activated.append(n)
        if activated:
            self._schemas_cache = None
        return activated

    def search_deferred(self, query: str, *, limit: int = 10) -> list[ToolSpec]:
        q = (query or "").strip().lower()
        deferred = [s for s in self._tools.values() if s.defer_loading and s.name not in self._activated_deferred]
        if not q:
            return deferred[:limit]
        terms = [t for t in q.split() if t]
        scored: list[tuple[int, ToolSpec]] = []
        for s in deferred:
            hay = f"{s.name} {s.description}".lower()
            score = sum(2 if t in s.name.lower() else (1 if t in hay else 0) for t in terms)
            if score > 0:
                scored.append((score, s))
        scored.sort(key=lambda item: (-item[0], item[1].name))
        return [s for _, s in scored[:limit]]

    def schemas(self) -> list[dict[str, Any]]:
        """Return cache-stable OpenAI tool schemas: eager core tools first, then deferred tools in activation order."""
        if self._schemas_cache is None:
            eager = [spec.to_openai_schema() for spec in self._tools.values() if not spec.defer_loading]
            activated = [
                self._tools[n].to_openai_schema()
                for n in self._activated_order
                if n in self._tools and self._tools[n].defer_loading
            ]
            self._schemas_cache = eager + activated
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
                # Identical-read deduplication: skip re-sending unchanged file slices within the same run.
                cache_key: tuple[str, int, int] | None = None
                cache_mtime: int = 0
                if tc.name == "read_file" and isinstance(tc.arguments.get("path"), str):
                    raw_p = tc.arguments["path"]
                    s_line = int(tc.arguments.get("start_line", 1) or 1)
                    e_line = int(tc.arguments.get("end_line", 250) or 250)
                    cand = pathlib.Path(raw_p)
                    if cand.is_file():
                        cache_mtime = cand.stat().st_mtime_ns
                        cache_key = (str(cand.resolve()), s_line, e_line)
                        if self._read_cache.get(cache_key) == cache_mtime:
                            return ToolResult(
                                call_id=tc.id,
                                name=tc.name,
                                content=f"[Unchanged since earlier read in this run: {raw_p} ({s_line}-{e_line})]",
                                ok=True,
                            )

                if inspect.iscoroutinefunction(spec.fn):
                    res = await asyncio.wait_for(spec.fn(**tc.arguments), timeout=spec.timeout_seconds)
                else:
                    res = await asyncio.wait_for(
                        asyncio.to_thread(spec.fn, **tc.arguments),
                        timeout=spec.timeout_seconds,
                    )
                    if inspect.isawaitable(res):
                        res = await asyncio.wait_for(res, timeout=spec.timeout_seconds)
                images: list[str] = []
                videos: list[str] = []
                if isinstance(res, ToolResult):
                    return res
                if isinstance(res, dict) and "content" in res and ("images" in res or "videos" in res):
                    text = str(res["content"])
                    images = [str(u) for u in (res.get("images") or []) if u]
                    videos = [str(u) for u in (res.get("videos") or []) if u]
                else:
                    text = res if isinstance(res, str) else str(res)
                if cache_key is not None and cache_mtime:
                    self._read_cache[cache_key] = cache_mtime
                elif tc.name in ("write_file", "edit_file", "multi_edit"):
                    self._read_cache.clear()
                spill_ref = None
                truncated = False
                if spill is not None:
                    text, spill_ref, truncated = spill.maybe_spill(text, label=tc.name)
                return ToolResult(
                    call_id=tc.id,
                    name=tc.name,
                    content=text,
                    images=images,
                    videos=videos,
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


def partition_tool_calls(calls: list[ToolCall], tools: ToolRegistry | None) -> list[tuple[bool, list[ToolCall]]]:
    """Batch consecutive concurrency-safe tools while serializing stateful tools."""
    batches: list[tuple[bool, list[ToolCall]]] = []
    for tc in calls:
        safe = tools.is_concurrency_safe(tc.name) if tools is not None else False
        if safe and batches and batches[-1][0]:
            batches[-1][1].append(tc)
        else:
            batches.append((safe, [tc]))
    return batches
