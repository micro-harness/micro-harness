# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/core/approval.py - Interactive approval gate and ask_user_question tool (adapted from deepseek-harness).

"""Interactive approval gate and ask_user_question tool (adapted from deepseek-harness)."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
import inspect
import json
from typing import Any

from ..tools.base import ToolSpec
from .events import EventBus
from .plugins import Disposer, PluginHost
from .types import StreamEvent, ToolCall, ToolResult

ApprovalCallback = Callable[[ToolCall, str], Awaitable[bool] | bool]
QuestionCallback = Callable[[str, list[str]], Awaitable[str] | str]


class ApprovalGate:
    """Waterfall hook requesting explicit approval for `write`/`exec` tool calls."""

    def __init__(
        self,
        *,
        callback: ApprovalCallback | None = None,
        policy: str = "ask",  # "ask" | "never"
    ) -> None:
        self.callback = callback
        self.policy = policy

    def attach(
        self,
        plugins: PluginHost,
        access_lookup: Callable[[str], str],
        *,
        event_bus: EventBus | None = None,
        session_id: str = "",
        priority: int = 90,
    ) -> Disposer:
        async def _hook(call: ToolCall, nxt: Callable[[Any], Any]) -> Any:
            access = access_lookup(call.name)
            if self.policy == "never" or access == "read" or self.callback is None:
                return await nxt(call)

            if event_bus is not None:
                await event_bus.emit(
                    StreamEvent(
                        type="approval.requested",
                        run_id="",
                        agent_id="",
                        session_id=session_id,
                        data={"call_id": call.id, "tool": call.name, "access": access, "args": call.arguments},
                        durable=True,
                    )
                )

            approved = self.callback(call, access)
            if inspect.isawaitable(approved):
                approved = await approved

            if event_bus is not None:
                await event_bus.emit(
                    StreamEvent(
                        type="approval.resolved",
                        run_id="",
                        agent_id="",
                        session_id=session_id,
                        data={"call_id": call.id, "tool": call.name, "approved": bool(approved)},
                        durable=True,
                    )
                )

            if not approved:
                return ToolResult(
                    call_id=call.id,
                    name=call.name,
                    content="",
                    ok=False,
                    error=f"APPROVAL_DENIED: user rejected {call.name!r}.",
                )
            return await nxt(call)

        return plugins.hook("tools/execute", _hook, priority=priority)


def make_ask_user_tool(
    callback: QuestionCallback,
    *,
    event_bus: EventBus | None = None,
    session_id: str = "",
) -> ToolSpec:
    """Create `ask_user_question` tool emitting `question.asked` events."""

    async def ask_user_question(question: str, options: list[str] | None = None) -> str:
        opts = list(options or [])
        if event_bus is not None:
            await event_bus.emit(
                StreamEvent(
                    type="question.asked",
                    run_id="",
                    agent_id="",
                    session_id=session_id,
                    data={"question": question, "options": opts},
                    durable=True,
                )
            )
        ans = callback(question, opts)
        if inspect.isawaitable(ans):
            ans = await ans
        return json.dumps({"answer": str(ans)})

    return ToolSpec(
        name="ask_user_question",
        fn=ask_user_question,
        description="Ask the user a clarifying question with optional multiple-choice options.",
        parameters={
            "type": "object",
            "properties": {
                "question": {"type": "string"},
                "options": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["question"],
        },
        access="read",
    )
