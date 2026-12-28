# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/tools/todo.py - Per-session Todo list tool.

"""Per-session Todo list tool.

Supports `allow_parallel_in_progress` and emits durable `todo.updated` events
so Web UIs and TUIs render live task checklists.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
from typing import Any

from ...core.events import EventBus
from ...core.types import StreamEvent
from ..base import ToolSpec


@dataclass(slots=True)
class TodoItem:
    id: str
    content: str
    status: str = "pending"  # "pending" | "in_progress" | "completed"

    def to_dict(self) -> dict[str, str]:
        return {"id": self.id, "content": self.content, "status": self.status}


class TodoStore:
    """Per-session task checklist with optional durable hydration across restarts."""

    def __init__(
        self,
        *,
        allow_parallel_in_progress: bool = True,
        loader: Any | None = None,
    ) -> None:
        self.allow_parallel_in_progress = allow_parallel_in_progress
        self._loader = loader
        self._items: dict[str, list[TodoItem]] = {}

    def set(self, session_id: str, raw_items: list[dict[str, Any]]) -> list[TodoItem]:
        items: list[TodoItem] = []
        in_prog = 0
        for idx, raw in enumerate(raw_items, 1):
            status = str(raw.get("status", "pending")).lower()
            if status not in ("pending", "in_progress", "completed"):
                status = "pending"
            if status == "in_progress":
                in_prog += 1
                if not self.allow_parallel_in_progress and in_prog > 1:
                    raise ValueError("Only one todo item may be in_progress when allow_parallel_in_progress=False.")
            items.append(
                TodoItem(
                    id=str(raw.get("id", f"t{idx}")),
                    content=str(raw.get("content", "")).strip(),
                    status=status,
                )
            )
        self._items[session_id] = items
        return items

    def clear(self, session_id: str) -> None:
        self._items[session_id] = []

    def get(self, session_id: str) -> list[TodoItem]:
        if session_id not in self._items and self._loader is not None:
            try:
                loaded = self._loader(session_id)
                if isinstance(loaded, list):
                    self.set(session_id, loaded)
                else:
                    self._items[session_id] = []
            except Exception:
                self._items[session_id] = []
        return list(self._items.get(session_id, ()))

    def as_dicts(self, session_id: str) -> list[dict[str, str]]:
        return [it.to_dict() for it in self.get(session_id)]


def make_todo_tools(
    store: TodoStore,
    *,
    session_id: str,
    event_bus: EventBus | None = None,
    run_id: str = "",
    agent_id: str = "",
) -> tuple[ToolSpec, ToolSpec]:
    """Create `todo_write` and `todo_read` ToolSpecs scoped to `session_id`."""

    async def todo_write(todos: list[dict[str, Any]]) -> str:
        items = store.set(session_id, todos)
        payload = [it.to_dict() for it in items]
        if event_bus is not None:
            await event_bus.emit(
                StreamEvent(
                    type="todo.updated",
                    run_id=run_id,
                    agent_id=agent_id,
                    session_id=session_id,
                    data={"todos": payload},
                    durable=True,
                )
            )
        return json.dumps({"ok": True, "count": len(payload), "todos": payload})

    def todo_read() -> str:
        return json.dumps({"todos": store.as_dicts(session_id)})

    write_spec = ToolSpec(
        name="todo_write",
        fn=todo_write,
        description="Replace the session todo checklist. Each item: {id, content, status: pending|in_progress|completed}.",
        parameters={
            "type": "object",
            "properties": {
                "todos": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "id": {"type": "string"},
                            "content": {"type": "string"},
                            "status": {"type": "string", "enum": ["pending", "in_progress", "completed"]},
                        },
                        "required": ["content", "status"],
                    },
                }
            },
            "required": ["todos"],
        },
        access="read",
    )
    read_spec = ToolSpec(
        name="todo_read",
        fn=todo_read,
        description="Read the current session todo checklist.",
        parameters={"type": "object", "properties": {}, "required": []},
        access="read",
    )
    return write_spec, read_spec
