# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/core/timeout_policy.py - Per-tool deadline waterfall hook adapted from deepseek-harness `timeout-policy`.

"""Per-tool deadline waterfall hook adapted from deepseek-harness `timeout-policy`."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any

from .events import EventBus
from .plugins import Disposer, PluginHost
from .types import StreamEvent, ToolCall, ToolResult


class TimeoutPolicy:
    """Applies per-tool hard timeouts via `tools/execute` waterfall."""

    def __init__(
        self,
        *,
        default_seconds: float = 30.0,
        overrides: dict[str, float] | None = None,
    ) -> None:
        self.default_seconds = max(0.05, float(default_seconds))
        self.overrides = dict(overrides or {})

    def limit_for(self, tool_name: str) -> float:
        return max(0.05, float(self.overrides.get(tool_name, self.default_seconds)))

    def attach(
        self,
        plugins: PluginHost,
        *,
        event_bus: EventBus | None = None,
        session_id: str = "",
        priority: int = 80,
    ) -> Disposer:
        async def _hook(call: ToolCall, nxt: Callable[[Any], Any]) -> Any:
            limit = self.limit_for(call.name)
            try:
                return await asyncio.wait_for(nxt(call), timeout=limit)
            except TimeoutError:
                if event_bus is not None:
                    await event_bus.emit(
                        StreamEvent(
                            type="tool.timeout",
                            run_id="",
                            agent_id="",
                            session_id=session_id,
                            data={"call_id": call.id, "tool": call.name, "timeout_seconds": limit},
                            durable=True,
                        )
                    )
                return ToolResult(
                    call_id=call.id,
                    name=call.name,
                    content="",
                    ok=False,
                    error=f"TIMEOUT: tool {call.name!r} exceeded {limit:.2f}s deadline.",
                )

        return plugins.hook("tools/execute", _hook, priority=priority)
