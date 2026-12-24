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
    steer_event: asyncio.Event = field(default_factory=asyncio.Event)
    messages: deque[Message] = field(default_factory=lambda: deque(maxlen=256))
    usage: Usage = field(default_factory=Usage)
    steps: int = 0
    started_at: float = field(default_factory=time.monotonic)
    variables: dict[str, Any] = field(default_factory=dict)
    event_payload: dict[str, Any] | None = None
    active_model_spec: str = ""
    model_resolver: Any = None
    skill_queue_getter: Any = None
    steer_queue_getter: Any = None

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

    def build_runtime_context_sections(self, recalled_context: str = "") -> list[dict[str, str]]:
        """Build ordered `evan` `runtime-context` snapshot sections."""
        import os
        import sys

        sections: list[dict[str, str]] = []
        if os.name == "nt":
            env_note = (
                f"OS: Windows ({sys.platform}), Shell: PowerShell 5.1 "
                "(do not use bash syntax like $(date) or &&; prefer run_python_batch or curl.exe over bare curl)."
            )
        else:
            env_note = f"OS: {sys.platform}, Shell: sh/bash"
        sections.append({"name": "environment", "text": env_note})
        if self.workspace_root is not None:
            sections.append({"name": "working_directory", "text": f"Working directory: {self.workspace_root}"})
        if self.permission_policy is not None:
            sections.append({"name": "permission_policy", "text": self.permission_policy.context_note()})
        if recalled_context:
            sections.append({"name": "runtime_memory_and_skills", "text": recalled_context})
        return sections

    def build_model_messages(self, recalled_context: str = "") -> list[Message]:
        """Keep Role.SYSTEM static for KV-cache stability; emit `evan` `<system-reminder>` runtime-context snapshot."""
        out: list[Message] = []
        if self.instructions:
            out.append(Message(role=Role.SYSTEM, content=self.instructions))
        sections = self.build_runtime_context_sections(recalled_context)
        if sections:
            body = "\n\n".join(s["text"] for s in sections)
            out.append(
                Message(
                    role=Role.USER,
                    content=f"<system-reminder>\nCurrent runtime context:\n{body}\n</system-reminder>",
                )
            )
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
