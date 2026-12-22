# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/core/goals.py - Same-session goal tracker adapted from deepseek-harness/packages/goal.

"""Same-session goal tracker adapted from deepseek-harness/packages/goal."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import time
from typing import Any

from ..tools.base import ToolSpec
from .events import EventBus
from .types import StreamEvent


@dataclass(slots=True)
class GoalRecord:
    objective: str
    status: str = "active"  # "active" | "completed" | "failed" | "paused"
    rounds: int = 0
    max_rounds: int = 12
    notes: str = ""
    updated_at: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return {
            "objective": self.objective,
            "status": self.status,
            "rounds": self.rounds,
            "max_rounds": self.max_rounds,
            "notes": self.notes,
            "updated_at": self.updated_at,
        }


class GoalStore:
    """Lightweight per-session goal state emitting durable `goal.updated` events."""

    def __init__(self) -> None:
        self._goals: dict[str, GoalRecord] = {}

    def set(self, session_id: str, objective: str, *, max_rounds: int = 12) -> GoalRecord:
        rec = GoalRecord(objective=objective.strip(), max_rounds=max(1, max_rounds))
        self._goals[session_id] = rec
        return rec

    def get(self, session_id: str) -> GoalRecord | None:
        return self._goals.get(session_id)

    def update(
        self,
        session_id: str,
        *,
        status: str | None = None,
        notes: str | None = None,
        increment_round: bool = False,
    ) -> GoalRecord:
        rec = self._goals.get(session_id)
        if rec is None:
            raise KeyError(f"No goal set for session {session_id!r}")
        if increment_round:
            rec.rounds += 1
            if rec.rounds >= rec.max_rounds and rec.status == "active":
                rec.status = "failed"
                rec.notes = f"max_rounds ({rec.max_rounds}) reached"
        if status is not None and status in ("active", "completed", "failed", "paused"):
            rec.status = status
        if notes is not None:
            rec.notes = notes
        rec.updated_at = time.time()
        return rec


def make_goal_tools(
    store: GoalStore,
    *,
    session_id: str,
    event_bus: EventBus | None = None,
    run_id: str = "",
    agent_id: str = "",
) -> tuple[ToolSpec, ToolSpec]:
    """Create `update_goal` and `get_goal` ToolSpecs scoped to `session_id`."""

    async def _emit(rec: GoalRecord) -> None:
        if event_bus is not None:
            await event_bus.emit(
                StreamEvent(
                    type="goal.updated",
                    run_id=run_id,
                    agent_id=agent_id,
                    session_id=session_id,
                    data=rec.to_dict(),
                    durable=True,
                )
            )

    async def update_goal(
        objective: str | None = None,
        status: str | None = None,
        notes: str | None = None,
        max_rounds: int = 12,
    ) -> str:
        existing = store.get(session_id)
        if existing is None or (objective and objective != existing.objective):
            rec = store.set(session_id, objective or "Unnamed goal", max_rounds=max_rounds)
            if status or notes:
                rec = store.update(session_id, status=status, notes=notes)
        else:
            rec = store.update(session_id, status=status, notes=notes)
        await _emit(rec)
        return json.dumps(rec.to_dict())

    def get_goal() -> str:
        rec = store.get(session_id)
        return json.dumps(rec.to_dict() if rec else {"goal": None})

    return (
        ToolSpec(
            name="update_goal",
            fn=update_goal,
            description="Create or update the persisted session goal (objective, status: active|completed|failed|paused, notes).",
            parameters={
                "type": "object",
                "properties": {
                    "objective": {"type": "string"},
                    "status": {"type": "string", "enum": ["active", "completed", "failed", "paused"]},
                    "notes": {"type": "string"},
                    "max_rounds": {"type": "integer"},
                },
                "required": [],
            },
            access="read",
        ),
        ToolSpec(
            name="get_goal",
            fn=get_goal,
            description="Read the current session goal and round count.",
            parameters={"type": "object", "properties": {}, "required": []},
            access="read",
        ),
    )
