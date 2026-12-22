# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/swarm/__init__.py - Lightweight logical Swarm engine (Phase 4).

"""Lightweight logical Swarm engine (Phase 4)."""

from .delegation import SubagentDelegator, SubagentHandle
from .models import AgentMessage, LogicalAgentState, SwarmError, SwarmResult, TaskNode, TaskStatus
from .orchestrator import Swarm
from .registry import DEFAULT_RECENT_CAP, MAX_ANCESTOR_HOPS, LogicalAgentRegistry
from .task_board import TaskBoard

__all__ = [
    "AgentMessage",
    "DEFAULT_RECENT_CAP",
    "LogicalAgentRegistry",
    "LogicalAgentState",
    "MAX_ANCESTOR_HOPS",
    "SubagentDelegator",
    "SubagentHandle",
    "Swarm",
    "SwarmError",
    "SwarmResult",
    "TaskBoard",
    "TaskNode",
    "TaskStatus",
]
