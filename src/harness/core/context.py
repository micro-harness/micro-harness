# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/core/context.py - ExecutionContext holding L0 working memory, token meter, and event helpers.

"""ExecutionContext holding L0 working memory, token meter, and event helpers."""

from __future__ import annotations

import asyncio
from collections import deque
from dataclasses import dataclass, field
import time
from typing import Any

from .events import EventBus
from .plugins import PluginHost
from .types import Budget, Message, Role, StreamEvent, Usage


def estimate_tokens(text: str) -> int:
    """Fast O(1) heuristic (~4 chars/token) to avoid tokenizer startup bloat."""
    return (len(text) + 3) // 4


@dataclass(slots=True)
class ExecutionContext:
    """Per-run execution handle passed to Architectures and tools."""

    run_id: str
    agent_id: str
    session_id: str
    model: Any
    instructions: str
    budget: Budget
    tools: Any
    event_bus: EventBus
    plugins: PluginHost
    memory: Any = None
    spill: Any = None
    permission_policy: Any = None
    time_context: Any = None
    client_time_zone: str | None = None
    agent_instructions: Any = None
    workspace_root: Any = None
    repeat_guard: Any = None
    cancel_event: asyncio.Event = field(default_factory=asyncio.Event)
    messages: deque[Message] = field(default_factory=lambda: deque(maxlen=256))
    usage: Usage = field(default_factory=Usage)
    steps: int = 0
    started_at: float = field(default_factory=time.monotonic)
    variables: dict[str, Any] = field(default_factory=dict)
    event_payload: dict[str, Any] | None = None
    active_model_spec: str = ""
    model_resolver: Any = None
    skill_queue_getter: Any = None

    @property
    def elapsed(self) -> float:
        return time.monotonic() - self.started_at

    @property
    def cancelled(self) -> bool:
        return self.cancel_event.is_set()

    def check_budget(self) -> str | None:
        return self.budget.check(steps=self.steps, usage=self.usage, elapsed=self.elapsed)

    def working_tokens(self) -> int:
        return sum(estimate_tokens(m.content) for m in self.messages)

    def add_message(self, msg: Message) -> None:
        self.messages.append(msg)

    def build_model_messages(self, recalled_context: str = "") -> list[Message]:
        out: list[Message] = []
        sys_parts: list[str] = []
        if self.instructions:
            sys_parts.append(self.instructions)
        if self.permission_policy is not None:
            sys_parts.append(self.permission_policy.context_note())
        if recalled_context:
            sys_parts.append(recalled_context)
        if sys_parts:
            out.append(Message(role=Role.SYSTEM, content="\n\n".join(sys_parts)))
        out.extend(self.messages)
        return out

    async def emit(
        self,
        event_type: str,
        data: dict[str, Any] | None = None,
        *,
        durable: bool = False,
    ) -> StreamEvent:
        ev = StreamEvent(
            type=event_type,
            run_id=self.run_id,
            agent_id=self.agent_id,
            session_id=self.session_id,
            data=data or {},
            durable=durable,
        )
        return await self.event_bus.emit(ev)
