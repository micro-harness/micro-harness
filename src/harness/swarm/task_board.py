# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/swarm/task_board.py - Compare-and-set (CAS) shared TaskBoard adapted from deepseek-harness agent-team.

"""Compare-and-set (CAS) shared TaskBoard adapted from deepseek-harness agent-team.

Features:
- Monotonic revision checks prevent stale updates from overwriting newer state.
- Dependency-gated claiming (all `depends_on` must be COMPLETED).
- Bounded task count (`max_tasks`).
- Non-blocking advisory warnings when active write_scopes overlap.
"""

from __future__ import annotations

from ..core.types import new_id
from .models import SwarmError, TaskNode, TaskStatus


class TaskBoard:
    """In-memory DAG task board with CAS ownership and overlap warnings."""

    __slots__ = ("_max_tasks", "_tasks")

    def __init__(self, *, max_tasks: int = 10_000) -> None:
        self._max_tasks = max_tasks
        self._tasks: dict[str, TaskNode] = {}

    def add(
        self,
        title: str,
        prompt: str,
        *,
        task_id: str | None = None,
        agent_id: str | None = None,
        depends_on: tuple[str, ...] = (),
        write_scope: tuple[str, ...] = (),
        max_retries: int = 1,
    ) -> TaskNode:
        if len(self._tasks) >= self._max_tasks:
            raise SwarmError("TEAM_TASK_LIMIT", f"Task board limit reached ({self._max_tasks}).")
        tid = task_id or new_id("task")
        node = TaskNode(
            id=tid,
            title=title,
            prompt=prompt,
            agent_id=agent_id,
            depends_on=depends_on,
            write_scope=write_scope,
            max_retries=max(0, max_retries),
        )
        self._tasks[tid] = node
        return node

    def get(self, task_id: str) -> TaskNode | None:
        return self._tasks.get(task_id)

    def all(self) -> dict[str, TaskNode]:
        return dict(self._tasks)

    def _require(self, task_id: str, expected_revision: int | None) -> TaskNode:
        node = self._tasks.get(task_id)
        if node is None:
            raise SwarmError("TEAM_TASK_NOT_FOUND", f"Unknown task: {task_id!r}")
        if expected_revision is not None and node.revision != expected_revision:
            raise SwarmError(
                "TEAM_TASK_CONFLICT",
                f"Stale revision for {task_id!r}: expected {expected_revision}, got {node.revision}",
            )
        return node

    def _check_overlap(self, node: TaskNode) -> list[str]:
        if not node.write_scope:
            return []
        mine = set(node.write_scope)
        warnings: list[str] = []
        for other in self._tasks.values():
            if other.id == node.id or other.status != TaskStatus.IN_PROGRESS:
                continue
            overlap = mine.intersection(other.write_scope)
            if overlap:
                warnings.append(f"write_scope overlaps active task {other.id!r}: {sorted(overlap)}")
        return warnings

    def unblocked_dependencies(self, node: TaskNode) -> bool:
        for dep_id in node.depends_on:
            dep = self._tasks.get(dep_id)
            if dep is None or dep.status != TaskStatus.COMPLETED:
                return False
        return True

    def claim(self, task_id: str, owner_id: str, *, expected_revision: int | None = None) -> TaskNode:
        node = self._require(task_id, expected_revision)
        if node.status != TaskStatus.PENDING:
            raise SwarmError("TEAM_TASK_BLOCKED", f"Task {task_id!r} is not pending (status={node.status}).")
        if not self.unblocked_dependencies(node):
            raise SwarmError("TEAM_TASK_BLOCKED", f"Task {task_id!r} has incomplete dependencies.")
        node.warnings = self._check_overlap(node)
        node.owner_id = owner_id
        node.status = TaskStatus.IN_PROGRESS
        node.attempts += 1
        node.revision += 1
        return node

    def complete(self, task_id: str, output: str, *, expected_revision: int | None = None) -> TaskNode:
        node = self._require(task_id, expected_revision)
        node.status = TaskStatus.COMPLETED
        node.output = output
        node.error = None
        node.revision += 1
        return node

    def fail(self, task_id: str, error: str, *, retry: bool = False, expected_revision: int | None = None) -> TaskNode:
        node = self._require(task_id, expected_revision)
        node.error = error
        if retry and node.attempts <= node.max_retries:
            node.status = TaskStatus.PENDING
            node.owner_id = None
        else:
            node.status = TaskStatus.FAILED
        node.revision += 1
        return node
