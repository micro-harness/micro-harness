# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/core/hooks.py - PreToolUse / PostToolUse hook registry.

"""PreToolUse / PostToolUse hooks over PluginHost `tools/execute`."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
import inspect
from typing import Any

from .plugins import Disposer, PluginHost
from .types import ToolCall, ToolResult


@dataclass(slots=True)
class HookDecision:
    allow: bool = True
    reason: str = ""
    updated_args: dict[str, Any] | None = None
    extra_context: str = ""


class HookRegistry:
    """Manages PreToolUse and PostToolUse hooks with waterfall attachment."""

    def __init__(self) -> None:
        self._pre: list[Callable[[ToolCall], Any]] = []
        self._post: list[Callable[[ToolCall, ToolResult], Any]] = []

    def pre_tool_use(self, fn: Callable[[ToolCall], Any]) -> Callable[[ToolCall], Any]:
        self._pre.append(fn)
        return fn

    def post_tool_use(self, fn: Callable[[ToolCall, ToolResult], Any]) -> Callable[[ToolCall, ToolResult], Any]:
        self._post.append(fn)
        return fn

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
