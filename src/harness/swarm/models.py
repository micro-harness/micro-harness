# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/swarm/models.py - Swarm data models using __slots__ dataclasses for O(N) compact memory (~1-2 KB/agent).

"""Swarm data models using __slots__ dataclasses for O(N) compact memory (~1-2 KB/agent)."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
import time
from typing import Any


class TaskStatus(StrEnum):
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class SwarmError(RuntimeError):
    """Typed error for CAS conflicts, blocked tasks, paused spawns, and caps."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(slots=True)
class LogicalAgentState:
    id: str
    agent_id: str
    parent_id: str | None = None
    role: str = "worker"
    status: str = "idle"
    namespace: str = ""
    depth: int = 0
    created_at: float = field(default_factory=time.time)
    finished_at: float | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class TaskNode:
    """Shared task board entry with CAS revision (adapted from deepseek-harness agent-team)."""

    id: str
    title: str
    prompt: str
    agent_id: str | None = None
    depends_on: tuple[str, ...] = ()
    write_scope: tuple[str, ...] = ()
    status: TaskStatus = TaskStatus.PENDING
    owner_id: str | None = None
    revision: int = 1
    attempts: int = 0
    max_retries: int = 1
    output: str = ""
    error: str | None = None
    warnings: list[str] = field(default_factory=list)


@dataclass(slots=True)
class AgentMessage:
    id: str
    sender_id: str
    recipient_id: str
    content: str
    metadata: dict[str, Any] = field(default_factory=dict)
    timestamp: float = field(default_factory=time.time)


@dataclass(slots=True)
class SwarmResult:
    results: dict[str, str]
    tasks: dict[str, TaskNode]
    peak_concurrency: int
    total_agents_registered: int
    failed_tasks: list[str] = field(default_factory=list)
    elapsed_ms: float = 0.0
