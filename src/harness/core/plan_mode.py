# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/core/plan_mode.py - Plan mode gate adapted from deepseek-harness `dsh-plan-mode`.

"""Plan mode gate adapted from deepseek-harness `dsh-plan-mode`.

Keeps the tool catalog stable for KV-cache reuse while blocking `write`/`exec`
mutations until `exit_plan_mode` submits an approved plan.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
import inspect
import json
from typing import Any

from ..tools.base import ToolSpec
from .events import EventBus
from .plugins import Disposer, PluginHost
from .types import StreamEvent, ToolCall, ToolResult

PLAN_MODE_CONTEXT = (
    "You are in plan mode. Explore using non-mutating reads/searches only. "
    "Do not edit/write files or run mutating commands until the plan is approved via `exit_plan_mode`."
)


class PlanModeGate:
    """Per-session read-only planning gate with `exit_plan_mode` approval callback."""

    name = "plan-mode"

    def __init__(self, *, active: bool = False) -> None:
        self.active = active
        self.last_plan: str = ""

    async def set_active(
        self,
        active: bool,
        *,
        event_bus: EventBus | None = None,
        session_id: str = "",
    ) -> None:
        self.active = bool(active)
        if event_bus is not None:
            await event_bus.emit(
                StreamEvent(
                    type="plan.mode",
                    run_id="",
                    agent_id="",
                    session_id=session_id,
                    data={"active": self.active},
                    durable=True,
                )
            )

    def attach(
        self,
        plugins: PluginHost,
        access_lookup: Callable[[str], str],
        *,
        priority: int = 95,
    ) -> Disposer:
        """Block `write`/`exec` tools while plan mode is active without removing them from schemas."""

        async def _guard(call: ToolCall, nxt: Callable[[Any], Any]) -> Any:
            if self.active and access_lookup(call.name) in ("write", "exec"):
                return ToolResult(
                    call_id=call.id,
                    name=call.name,
                    content="",
                    ok=False,
                    error=f"PLAN_MODE_BLOCKED: {call.name!r} is disabled while in plan mode. Submit plan via exit_plan_mode first.",
                )
            return await nxt(call)

        return plugins.hook("tools/execute", _guard, priority=priority)

    def make_exit_tool(
        self,
        *,
        event_bus: EventBus | None = None,
        session_id: str = "",
        approver: Callable[[str], Awaitable[bool] | bool] | None = None,
    ) -> ToolSpec:
        async def exit_plan_mode(plan_markdown: str) -> str:
            self.last_plan = plan_markdown
            if event_bus is not None:
                await event_bus.emit(
                    StreamEvent(
                        type="plan.submitted",
                        run_id="",
                        agent_id="",
                        session_id=session_id,
                        data={"plan": plan_markdown},
                        durable=True,
                    )
                )
            approved = True
            if approver is not None:
                res = approver(plan_markdown)
                approved = bool(await res if inspect.isawaitable(res) else res)
            if approved:
                await self.set_active(False, event_bus=event_bus, session_id=session_id)
            return json.dumps({"approved": approved, "plan_mode_active": self.active})

        return ToolSpec(
            name="exit_plan_mode",
            fn=exit_plan_mode,
            description="Submit the final implementation plan markdown for approval and exit plan mode.",
            parameters={
                "type": "object",
                "properties": {"plan_markdown": {"type": "string"}},
                "required": ["plan_markdown"],
            },
            access="read",
        )
