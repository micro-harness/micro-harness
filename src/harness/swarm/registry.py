# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/swarm/registry.py - O(1) logical agent registry adapted from hermes-agent/agent/subagents/registry.py.

"""O(1) logical agent registry adapted from hermes-agent/agent/subagents/registry.py.

Features:
- Lightweight logical records (no OS processes/threads).
- Bounded ancestor walk (`MAX_ANCESTOR_HOPS = 8`).
- Bounded FIFO retention of completed entries (`recent_cap = 200`).
- Global spawn pause gate (`set_spawn_paused` / `is_spawn_paused`).
"""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Iterator

from ..core.types import new_id
from .models import LogicalAgentState, SwarmError

MAX_ANCESTOR_HOPS = 8
DEFAULT_RECENT_CAP = 200


class LogicalAgentRegistry:
    """Manages thousands of lightweight logical agent records in bounded RAM."""

    __slots__ = ("_max_agents", "_recent_cap", "_spawn_paused", "_active", "_recent")

    def __init__(self, *, max_agents: int = 10_000, recent_cap: int = DEFAULT_RECENT_CAP) -> None:
        self._max_agents = max_agents
        self._recent_cap = max(1, recent_cap)
        self._spawn_paused = False
        self._active: dict[str, LogicalAgentState] = {}
        self._recent: OrderedDict[str, LogicalAgentState] = OrderedDict()

    @property
    def active_count(self) -> int:
        return len(self._active)

    @property
    def recent_count(self) -> int:
        return len(self._recent)

    def set_spawn_paused(self, paused: bool) -> bool:
        self._spawn_paused = bool(paused)
        return self._spawn_paused

    def is_spawn_paused(self) -> bool:
        return self._spawn_paused

    def spawn(
        self,
        *,
        agent_id: str,
        parent_id: str | None = None,
        role: str = "worker",
        namespace: str | None = None,
        instance_id: str | None = None,
    ) -> LogicalAgentState:
        if self._spawn_paused:
            raise SwarmError("SWARM_SPAWN_PAUSED", "New agent spawns are currently paused.")
        if len(self._active) >= self._max_agents:
            raise SwarmError("SWARM_MAX_AGENTS", f"Logical agent limit reached ({self._max_agents}).")

        depth = 0
        if parent_id is not None:
            parent = self._active.get(parent_id) or self._recent.get(parent_id)
            if parent is not None:
                depth = parent.depth + 1
            if depth > MAX_ANCESTOR_HOPS:
                raise SwarmError("SWARM_MAX_DEPTH", f"Exceeded MAX_ANCESTOR_HOPS ({MAX_ANCESTOR_HOPS}).")

        lid = instance_id or new_id("ag")
        state = LogicalAgentState(
            id=lid,
            agent_id=agent_id,
            parent_id=parent_id,
            role=role,
            status="idle",
            namespace=namespace or f"private:{agent_id}:{lid}",
            depth=depth,
        )
        self._active[lid] = state
        return state

    def get(self, instance_id: str) -> LogicalAgentState | None:
        return self._active.get(instance_id) or self._recent.get(instance_id)

    def ancestors(self, instance_id: str) -> Iterator[LogicalAgentState]:
        """Yield ancestors nearest-first, bounded by MAX_ANCESTOR_HOPS."""
        cur = self.get(instance_id)
        for _ in range(MAX_ANCESTOR_HOPS):
            if cur is None or cur.parent_id is None:
                return
            parent = self.get(cur.parent_id)
            if parent is None:
                return
            yield parent
            cur = parent

    def terminate(self, instance_id: str, *, status: str = "completed") -> LogicalAgentState | None:
        """Move agent from active map to bounded FIFO recent history."""
        import time

        state = self._active.pop(instance_id, None)
        if state is None:
            return None
        state.status = status
        state.finished_at = time.time()
        self._recent[instance_id] = state
        while len(self._recent) > self._recent_cap:
            self._recent.popitem(last=False)
        return state
