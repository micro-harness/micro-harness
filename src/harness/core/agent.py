# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/core/agent.py - Immutable Agent definition decoupled from Runtime and MemoryIdentity.

"""Immutable Agent definition decoupled from Runtime and MemoryIdentity."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from .types import Budget


@dataclass(frozen=True, slots=True)
class Agent:
    """Lightweight agent definition. Can be reused across runtimes and sessions."""

    id: str = "default"
    model: Any = "mock:default"
    instructions: str = ""
    architecture: Any = "react"
    tools: tuple[Any, ...] = ()
    memory: str | dict[str, Any] = "persistent"
    budget: Budget = field(default_factory=Budget)
    metadata: dict[str, Any] = field(default_factory=dict)

    def with_architecture(self, architecture: Any) -> Agent:
        return Agent(
            id=self.id,
            model=self.model,
            instructions=self.instructions,
            architecture=architecture,
            tools=self.tools,
            memory=self.memory,
            budget=self.budget,
            metadata=dict(self.metadata),
        )

    def with_model(self, model: Any) -> Agent:
        return Agent(
            id=self.id,
            model=model,
            instructions=self.instructions,
            architecture=self.architecture,
            tools=self.tools,
            memory=self.memory,
            budget=self.budget,
            metadata=dict(self.metadata),
        )

    def with_instructions(self, instructions: str) -> Agent:
        return Agent(
            id=self.id,
            model=self.model,
            instructions=instructions,
            architecture=self.architecture,
            tools=self.tools,
            memory=self.memory,
            budget=self.budget,
            metadata=dict(self.metadata),
        )

    async def run(
        self,
        prompt: str,
        *,
        session_id: str | None = None,
        runtime: Any | None = None,
    ) -> Any:
        """Ergonomic fast path: lazily creates a local in-memory Runtime if omitted."""
        if runtime is None:
            from .runtime import Runtime

            runtime = Runtime()
        return await runtime.run(self, prompt, session_id=session_id)
