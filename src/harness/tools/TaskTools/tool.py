# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/tools/TaskTools/tool.py - TaskTools (`task_create`, `task_get`, `task_list`, `task_update`, `task_output`, `task_stop`).

"""Structured session task board and background subagent task tools."""

from __future__ import annotations

import asyncio
import json
import pathlib
import re
import time
import uuid
from typing import Any

from ..base import ToolSpec
from ..shared.state import _TASKS


def make_task_tools(
    *,
    runtime: Any = None,
    session_id: str = "default",
) -> tuple[ToolSpec, ...]:
    storage_dir = getattr(runtime, "_storage_path", None) if runtime is not None else None
    tasks_file = (
        pathlib.Path(storage_dir) / "tasks" / f"{re.sub(r'[^A-Za-z0-9_.-]+', '_', session_id)}.json"
        if storage_dir
        else None
    )

    def _save_tasks() -> None:
        if tasks_file is None:
            return
        try:
            tasks_file.parent.mkdir(parents=True, exist_ok=True)
            tasks_file.write_text(json.dumps({"tasks": _TASKS}, indent=2), encoding="utf-8")
        except OSError:
            pass

    def task_create(
        subject: str,
        description: str = "",
        active_form: str = "",
        metadata: dict[str, Any] | None = None,
    ) -> str:
        """Create a structured task in the session task board."""
        tid = f"task_{uuid.uuid4().hex[:8]}"
        _TASKS[tid] = {
            "id": tid,
            "subject": subject.strip(),
            "description": description.strip(),
            "activeForm": active_form.strip() or subject.strip(),
            "status": "pending",
            "owner": "",
            "blocks": [],
            "blockedBy": [],
            "metadata": dict(metadata or {}),
            "createdAt": time.time(),
        }
        _save_tasks()
        return json.dumps({"id": tid, "task": _TASKS[tid]})

    def task_get(task_id: str) -> str:
        """Retrieve full details of a task by ID."""
        t = _TASKS.get(task_id.strip())
        if t is None:
            return json.dumps({"error": f"Unknown task: {task_id}"})
        return json.dumps(t)

    def task_list() -> str:
        """List all tasks on the session task board."""
        items = [
            {
                "id": t["id"],
                "subject": t["subject"],
                "status": t["status"],
                "owner": t["owner"],
                "blocks": t.get("blocks", []),
                "blockedBy": t.get("blockedBy", []),
                "activeForm": t.get("activeForm", ""),
            }
            for t in _TASKS.values()
        ]
        return json.dumps({"tasks": items})

    def task_update(
        task_id: str,
        status: str | None = None,
        subject: str | None = None,
        description: str | None = None,
        active_form: str | None = None,
        owner: str | None = None,
        add_blocks: list[str] | None = None,
        add_blocked_by: list[str] | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> str:
        """Update a task's status, subject, description, activeForm, owner, bidirectional blockers, or metadata."""
        tid = task_id.strip()
        t = _TASKS.get(tid)
        if t is None:
            return json.dumps({"success": False, "taskId": tid, "updatedFields": [], "error": "Task not found"})
        if status == "deleted":
            _TASKS.pop(tid, None)
            for other in _TASKS.values():
                if tid in other.get("blocks", []):
                    other["blocks"].remove(tid)
                if tid in other.get("blockedBy", []):
                    other["blockedBy"].remove(tid)
            _save_tasks()
            return json.dumps({"success": True, "taskId": tid, "deleted": tid, "updatedFields": ["status"]})

        updated_fields: list[str] = []
        status_change: dict[str, str] | None = None
        if status is not None and status != t["status"]:
            status_change = {"from": t["status"], "to": status}
            t["status"] = status
            updated_fields.append("status")
        if subject is not None and subject != t["subject"]:
            t["subject"] = subject
            updated_fields.append("subject")
        if description is not None and description != t["description"]:
            t["description"] = description
            updated_fields.append("description")
        if active_form is not None and active_form != t.get("activeForm"):
            t["activeForm"] = active_form
            updated_fields.append("activeForm")
        if owner is not None and owner != t["owner"]:
            t["owner"] = owner
            updated_fields.append("owner")
        if add_blocks:
            for target_id in add_blocks:
                if target_id not in t["blocks"]:
                    t["blocks"].append(target_id)
                other = _TASKS.get(target_id)
                if other is not None and tid not in other["blockedBy"]:
                    other["blockedBy"].append(tid)
            updated_fields.append("blocks")
        if add_blocked_by:
            for bid in add_blocked_by:
                if bid not in t["blockedBy"]:
                    t["blockedBy"].append(bid)
                other = _TASKS.get(bid)
                if other is not None and tid not in other["blocks"]:
                    other["blocks"].append(tid)
            updated_fields.append("blockedBy")
        if isinstance(metadata, dict):
            meta = t.setdefault("metadata", {})
            for mk, mv in metadata.items():
                if mv is None:
                    meta.pop(mk, None)
                else:
                    meta[mk] = mv
            updated_fields.append("metadata")
        _save_tasks()
        out: dict[str, Any] = {"success": True, "taskId": tid, "updatedFields": updated_fields, "task": t}
        if status_change is not None:
            out["statusChange"] = status_change
        return json.dumps(out)

    async def task_output(task_id: str, block: bool = False, timeout_seconds: float = 30.0) -> str:
        """Retrieve status and output of a running/completed subagent or task by ID."""
        tid = task_id.strip()
        if runtime is not None:
            delegator = getattr(runtime, "_delegators", {}).get(session_id)
            if delegator is not None and tid in getattr(delegator, "handles", {}):
                handle = delegator.handles[tid]
                if block and handle.status == "running" and handle._task is not None:
                    try:
                        await asyncio.wait_for(
                            asyncio.shield(handle._task),
                            timeout=max(0.5, min(float(timeout_seconds), 300.0)),
                        )
                    except asyncio.TimeoutError:
                        pass
                return json.dumps({
                    "retrieval_status": "success" if handle.status != "running" else "running",
                    "task": {
                        "task_id": handle.task_id,
                        "task_type": "subagent",
                        "status": handle.status,
                        "description": handle.label,
                        "output": handle.output,
                        "error": handle.error,
                    },
                })
        t = _TASKS.get(tid)
        if t is not None:
            return json.dumps({"retrieval_status": "success", "task": t})
        return json.dumps({"retrieval_status": "not_found", "error": f"Unknown task_id: {tid}"})

    async def task_stop(task_id: str) -> str:
        """Stop a running subagent or mark a task stopped."""
        if runtime is not None:
            delegator = getattr(runtime, "_delegators", {}).get(session_id)
            if delegator is not None and task_id in getattr(delegator, "handles", {}):
                res = await delegator.interrupt(task_id, reason="Stopped by task_stop")
                return json.dumps({"stopped": True, "task_id": task_id, "detail": str(res)})
        t = _TASKS.get(task_id.strip())
        if t is not None:
            t["status"] = "stopped"
            _save_tasks()
            return json.dumps({"stopped": True, "task_id": task_id})
        return json.dumps({"stopped": False, "error": f"Unknown task_id: {task_id}"})

    return (
        ToolSpec(
            name="task_create",
            fn=task_create,
            description="Create a structured task in the session task board.",
            parameters={
                "type": "object",
                "properties": {
                    "subject": {"type": "string"},
                    "description": {"type": "string"},
                    "active_form": {"type": "string"},
                },
                "required": ["subject"],
            },
            access="write",
            defer_loading=True,
        ),
        ToolSpec(
            name="task_get",
            fn=task_get,
            description="Retrieve full details of a task by ID.",
            parameters={"type": "object", "properties": {"task_id": {"type": "string"}}, "required": ["task_id"]},
            access="read",
            defer_loading=True,
        ),
        ToolSpec(
            name="task_list",
            fn=task_list,
            description="List all tasks on the session task board.",
            parameters={"type": "object", "properties": {}, "required": []},
            access="read",
            defer_loading=True,
        ),
        ToolSpec(
            name="task_update",
            fn=task_update,
            description="Update a task's status, subject, description, activeForm, owner, bidirectional blockers, or metadata.",
            parameters={
                "type": "object",
                "properties": {
                    "task_id": {"type": "string"},
                    "status": {"type": "string", "enum": ["pending", "in_progress", "completed", "deleted"]},
                    "subject": {"type": "string"},
                    "description": {"type": "string"},
                    "active_form": {"type": "string"},
                    "owner": {"type": "string"},
                    "add_blocks": {"type": "array", "items": {"type": "string"}},
                    "add_blocked_by": {"type": "array", "items": {"type": "string"}},
                    "metadata": {"type": "object"},
                },
                "required": ["task_id"],
            },
            access="write",
            defer_loading=True,
        ),
        ToolSpec(
            name="task_output",
            fn=task_output,
            description="Retrieve status and output of a running or completed subagent/task by ID (optional blocking wait).",
            parameters={
                "type": "object",
                "properties": {
                    "task_id": {"type": "string"},
                    "block": {"type": "boolean"},
                    "timeout_seconds": {"type": "number"},
                },
                "required": ["task_id"],
            },
            access="read",
            defer_loading=True,
        ),
        ToolSpec(
            name="task_stop",
            fn=task_stop,
            description="Stop a running subagent or mark a task stopped.",
            parameters={"type": "object", "properties": {"task_id": {"type": "string"}}, "required": ["task_id"]},
            access="write",
            defer_loading=True,
        ),
    )
