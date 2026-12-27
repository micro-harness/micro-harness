# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/extensibility/hooks.py - PreToolUse / PostToolUse hook registry.

"""PreToolUse / PostToolUse hooks over PluginHost `tools/execute`."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
import inspect
from typing import Any

from .plugins import Disposer, PluginHost
from ..core.types import ToolCall, ToolResult


@dataclass(slots=True)
class HookDecision:
    allow: bool = True
    reason: str = ""
    updated_args: dict[str, Any] | None = None
    extra_context: str = ""


@dataclass(slots=True)
class StopHookResult:
    blocking_errors: list[str] = field(default_factory=list)
    prevent_continuation: bool = False
    extra_context: list[str] = field(default_factory=list)


class HookRegistry:
    """Manages PreToolUse, PostToolUse, Stop, SessionStart, PreCompact, and SubagentStop hooks."""

    def __init__(self) -> None:
        self._pre: list[Callable[[ToolCall], Any]] = []
        self._post: list[Callable[[ToolCall, ToolResult], Any]] = []
        self._stop: list[Callable[[dict[str, Any]], Any]] = []
        self._lifecycle: dict[str, list[Callable[[dict[str, Any]], Any]]] = {
            "SessionStart": [],
            "PreCompact": [],
            "SubagentStop": [],
        }

    def pre_tool_use(self, fn: Callable[[ToolCall], Any]) -> Callable[[ToolCall], Any]:
        self._pre.append(fn)
        return fn

    def post_tool_use(self, fn: Callable[[ToolCall, ToolResult], Any]) -> Callable[[ToolCall, ToolResult], Any]:
        self._post.append(fn)
        return fn

    def on_stop(self, fn: Callable[[dict[str, Any]], Any]) -> Callable[[dict[str, Any]], Any]:
        """Register a Stop hook; returning `HookDecision(allow=False, reason=...)` blocks stopping."""
        self._stop.append(fn)
        return fn

    def on_lifecycle(self, event_name: str, fn: Callable[[dict[str, Any]], Any]) -> Callable[[dict[str, Any]], Any]:
        """Register a lifecycle hook (`SessionStart`, `PreCompact`, `SubagentStop`)."""
        self._lifecycle.setdefault(event_name, []).append(fn)
        return fn

    async def run_stop_hooks(self, context: dict[str, Any]) -> StopHookResult:
        """Execute Stop hooks when the agent is about to end a turn."""
        out = StopHookResult()
        for fn in self._stop:
            res = fn(context)
            if inspect.isawaitable(res):
                res = await res
            if isinstance(res, HookDecision):
                if not res.allow:
                    out.blocking_errors.append(res.reason or "Blocked by Stop hook")
                if res.extra_context:
                    out.extra_context.append(res.extra_context)
            elif isinstance(res, dict):
                if res.get("prevent_continuation"):
                    out.prevent_continuation = True
                if res.get("block") or res.get("allow") is False:
                    out.blocking_errors.append(str(res.get("reason") or "Blocked by Stop hook"))
                if res.get("extra_context"):
                    out.extra_context.append(str(res["extra_context"]))
        return out

    async def run_lifecycle(self, event_name: str, context: dict[str, Any]) -> list[str]:
        """Execute lifecycle hooks (`SessionStart`, `PreCompact`, `SubagentStop`) and collect extra context."""
        extras: list[str] = []
        for fn in self._lifecycle.get(event_name, ()):
            res = fn(context)
            if inspect.isawaitable(res):
                res = await res
            if isinstance(res, HookDecision) and res.extra_context:
                extras.append(res.extra_context)
            elif isinstance(res, str) and res.strip():
                extras.append(res.strip())
        return extras

    def attach(self, plugins: PluginHost, *, priority: int = 20) -> Disposer:
        """Mount PreToolUse / PostToolUse onto `tools/execute` waterfall."""

        async def _hook(call: ToolCall, nxt: Callable[[ToolCall], Any]) -> ToolResult:
            cur_call = call
            for pre in self._pre:
                res = pre(cur_call)
                if inspect.isawaitable(res):
                    res = await res
                if isinstance(res, HookDecision):
                    if not res.allow:
                        return ToolResult(
                            call_id=cur_call.id,
                            name=cur_call.name,
                            content="",
                            ok=False,
                            error=res.reason or f"Blocked by PreToolUse hook for {cur_call.name}",
                        )
                    if res.updated_args is not None:
                        cur_call = ToolCall(id=cur_call.id, name=cur_call.name, arguments=res.updated_args)
            result: ToolResult = await nxt(cur_call)
            for post in self._post:
                pres = post(cur_call, result)
                if inspect.isawaitable(pres):
                    pres = await pres
                if isinstance(pres, HookDecision) and pres.extra_context and result.ok:
                    result = ToolResult(
                        call_id=result.call_id,
                        name=result.name,
                        content=f"{result.content}\n{pres.extra_context}" if result.content else pres.extra_context,
                        ok=result.ok,
                        error=result.error,
                        spill_ref=result.spill_ref,
                        truncated=result.truncated,
                    )
            return result

        return plugins.hook("tools/execute", _hook, priority=priority)
