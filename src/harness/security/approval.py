# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/security/approval.py - Interactive approval gate and ask_user_question tool.

"""Interactive approval gate and ask_user_question tool."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
import asyncio
import inspect
import json
from typing import Any

from ..tools.base import ToolSpec
from ..core.events import EventBus
from ..extensibility.plugins import Disposer, PluginHost
from ..core.types import StreamEvent, ToolCall, ToolResult

ApprovalCallback = Callable[[ToolCall, str], Awaitable[bool] | bool]
QuestionCallback = Callable[[str, list[str]], Awaitable[str] | str]

_PENDING_APPROVALS: dict[str, asyncio.Future[bool]] = {}


async def wait_for_approval(call_id: str, *, timeout_s: float = 300.0) -> bool:
    """Await a user approval decision for `call_id` (returns False on timeout)."""
    loop = asyncio.get_running_loop()
    fut: asyncio.Future[bool] = loop.create_future()
    _PENDING_APPROVALS[call_id] = fut
    try:
        return bool(await asyncio.wait_for(fut, timeout=timeout_s))
    except asyncio.TimeoutError:
        return False
    finally:
        _PENDING_APPROVALS.pop(call_id, None)


def resolve_pending_approval(call_id: str, approved: bool) -> bool:
    """Resolve a waiting approval future with True (approve) or False (deny)."""
    fut = _PENDING_APPROVALS.pop(call_id, None)
    if fut is None or fut.done():
        return False
    fut.set_result(bool(approved))
    return True


def cancel_pending_approvals() -> int:
    """Deny and clear all pending approval futures."""
    n = 0
    for cid in list(_PENDING_APPROVALS):
        fut = _PENDING_APPROVALS.pop(cid, None)
        if fut is not None and not fut.done():
            fut.set_result(False)
            n += 1
    return n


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
