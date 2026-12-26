# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/tools/deferred_tools.py - Deferred built-in runtime tools.

"""Deferred built-in runtime tools (`config_manage`, `exit_worktree`, `task_*`, `team_*`, `send_message`, `list_mcp_resources`, `read_mcp_resource`, `brief_user`)."""

from __future__ import annotations

import json
import pathlib
import subprocess
import time
import uuid
from typing import Any

from .base import ToolSpec


# In-memory per-process stores for structured tasks and teams (persisted to workspace if needed)
_TASKS: dict[str, dict[str, Any]] = {}
_TEAMS: dict[str, dict[str, Any]] = {}
_MAILBOX: dict[str, list[dict[str, Any]]] = {}


def make_deferred_tools(
    workspace_root: pathlib.Path,
    *,
    runtime: Any = None,
    session_id: str = "default",
    mcp_clients: list[Any] | None = None,
) -> tuple[ToolSpec, ...]:
    """Return deferred ToolSpecs for Config, ExitWorktree, Task*, Team*, SendMessage, McpResource*, and Brief."""
    root = workspace_root.resolve()

    async def config_manage(setting: str, value: str | bool | int | float | None = None) -> str:
        """Get or set a runtime setting (`thinking_depth`, `model`, `permissions.defaultMode`)."""
        key = (setting or "").strip()
        if not key:
            return json.dumps({"success": False, "error": "setting is required"})
        if value is None:
            cur: Any = None
            if runtime is not None:
                if key == "thinking_depth":
                    cur = getattr(runtime, "_thinking_depths", {}).get(session_id, "medium")
                elif key == "model":
                    cur = runtime.get_active_model_override(session_id)
                elif key == "permissions.defaultMode":
                    cur = str(runtime.get_permission_policy(session_id).mode)
            return json.dumps({"success": True, "operation": "get", "setting": key, "value": cur})

        if runtime is not None:
            if key == "thinking_depth":
                depth = str(value).strip().lower()
                if depth not in ("off", "low", "medium", "high"):
                    return json.dumps({"success": False, "error": f"Invalid thinking_depth: {depth}"})
                if not hasattr(runtime, "_thinking_depths"):
                    runtime._thinking_depths = {}
                runtime._thinking_depths[session_id] = depth
            elif key == "model":
                runtime.set_active_model_override(session_id, str(value))
            elif key == "permissions.defaultMode":
                await runtime.set_permission_mode(session_id, str(value))
            else:
                return json.dumps({"success": False, "error": f"Unsupported setting: {key}"})
        return json.dumps({"success": True, "operation": "set", "setting": key, "value": value})

    def exit_worktree(worktree_path: str, action: str = "keep", discard_changes: bool = False) -> str:
        """Keep or remove a git worktree created by `create_worktree`."""
        wt = pathlib.Path(worktree_path).resolve()
        if not wt.exists():
            return json.dumps({"success": False, "error": f"Worktree path does not exist: {wt}"})
        act = (action or "keep").strip().lower()
        if act == "keep":
            return json.dumps({"success": True, "action": "keep", "worktreePath": str(wt)})
        if act != "remove":
            return json.dumps({"success": False, "error": f"Invalid action: {action!r}"})

        status_proc = subprocess.run(
            ["git", "status", "--short"],
            cwd=str(wt),
            capture_output=True,
            text=True,
            timeout=10.0,
        )
        dirty = [ln for ln in status_proc.stdout.splitlines() if ln.strip()]
        if dirty and not discard_changes:
            return json.dumps(
                {
                    "success": False,
                    "error": "Worktree has uncommitted changes; pass discard_changes=true to force removal.",
                    "dirtyFiles": dirty[:20],
                }
            )
        cmd = ["git", "worktree", "remove"]
        if discard_changes:
            cmd.append("--force")
        cmd.append(str(wt))
        rm_proc = subprocess.run(cmd, cwd=str(root), capture_output=True, text=True, timeout=15.0)
        if rm_proc.returncode != 0:
            return json.dumps({"success": False, "error": rm_proc.stderr.strip() or rm_proc.stdout.strip()})
        return json.dumps({"success": True, "action": "remove", "worktreePath": str(wt), "discardedFiles": len(dirty)})

    def task_create(subject: str, description: str = "", active_form: str = "") -> str:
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
            "createdAt": time.time(),
        }
        return json.dumps({"id": tid, "task": _TASKS[tid]})

    def task_get(task_id: str) -> str:
        """Retrieve a task by ID."""
        t = _TASKS.get(task_id.strip())
        if t is None:
            return json.dumps({"error": f"Unknown task: {task_id}"})
        return json.dumps(t)

    def task_list() -> str:
        """List all tasks on the session task board."""
        items = [
            {"id": t["id"], "subject": t["subject"], "status": t["status"], "owner": t["owner"], "blockedBy": t["blockedBy"]}
            for t in _TASKS.values()
        ]
        return json.dumps({"tasks": items})

    def task_update(
        task_id: str,
        status: str | None = None,
        subject: str | None = None,
        description: str | None = None,
        owner: str | None = None,
        add_blocked_by: list[str] | None = None,
    ) -> str:
        """Update a task's status, subject, description, owner, or dependencies."""
        t = _TASKS.get(task_id.strip())
        if t is None:
            return json.dumps({"success": False, "error": f"Unknown task: {task_id}"})
        if status == "deleted":
            _TASKS.pop(task_id.strip(), None)
            return json.dumps({"success": True, "deleted": task_id})
        if status is not None:
            t["status"] = status
        if subject is not None:
            t["subject"] = subject
        if description is not None:
            t["description"] = description
        if owner is not None:
            t["owner"] = owner
        if add_blocked_by:
            for bid in add_blocked_by:
                if bid not in t["blockedBy"]:
                    t["blockedBy"].append(bid)
        return json.dumps({"success": True, "task": t})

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
            return json.dumps({"stopped": True, "task_id": task_id})
        return json.dumps({"stopped": False, "error": f"Unknown task_id: {task_id}"})

    def team_create(team_name: str, description: str = "") -> str:
        """Create a named team for coordinating multiple subagents."""
        name = team_name.strip()
        if not name:
            return json.dumps({"success": False, "error": "team_name is required"})
        _TEAMS[name] = {"name": name, "description": description.strip(), "members": [], "createdAt": time.time()}
        _MAILBOX.setdefault(name, [])
        return json.dumps({"success": True, "team": _TEAMS[name]})

    def team_delete(team_name: str) -> str:
        """Delete a team and its mailbox."""
        name = team_name.strip()
        existed = name in _TEAMS
        _TEAMS.pop(name, None)
        _MAILBOX.pop(name, None)
        return json.dumps({"success": existed, "team_name": name})

    def send_message(to: str, message: str, summary: str = "") -> str:
        """Send a message to a teammate, team channel (`*`), or live subagent."""
        target = to.strip()
        entry = {"to": target, "message": message, "summary": summary or message[:60], "ts": time.time()}
        _MAILBOX.setdefault(target, []).append(entry)
        steered = False
        if runtime is not None:
            delegator = getattr(runtime, "_delegators", {}).get(session_id)
            if delegator is not None:
                for h in getattr(delegator, "handles", {}).values():
                    if target in (h.task_id, h.agent_id, h.label, h.session_id):
                        runtime.steer(h.session_id, message)
                        steered = True
                        break
        return json.dumps({"sent": True, "to": target, "steered": steered, "summary": entry["summary"]})

    async def monitor(command: str, timeout_seconds: float = 120.0, description: str = "") -> str:
        """Wait on a condition (e.g. an until-loop watching a file/port/URL) without blocking run_shell."""
        import asyncio
        from .shell import find_git_bash

        dur = max(1.0, min(float(timeout_seconds), 300.0))
        bash = find_git_bash()
        if bash:
            proc = await asyncio.create_subprocess_exec(
                bash, "-lc", command,
                cwd=str(root),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
        else:
            proc = await asyncio.create_subprocess_shell(
                command,
                cwd=str(root),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
        try:
            out, _ = await asyncio.wait_for(proc.communicate(), timeout=dur)
            text = (out or b"").decode("utf-8", errors="replace")
            return f"Monitor finished (exit={proc.returncode}, desc={description or 'watch'}):\n{text[:4000]}"
        except asyncio.TimeoutError:
            proc.kill()
            return f"Monitor timed out after {dur:.0f}s (desc={description or 'watch'})."

    async def list_mcp_resources(server: str = "") -> str:
        """List resources exposed by connected MCP servers."""
        out: list[dict[str, Any]] = []
        for cl in mcp_clients or []:
            sname = getattr(cl, "name", "mcp")
            if server and sname != server:
                continue
            list_fn = getattr(cl, "list_resources", None)
            if callable(list_fn):
                try:
                    res = await list_fn()
                    out.extend(res or [])
                except Exception as exc:
                    out.append({"server": sname, "error": str(exc)})
        return json.dumps({"resources": out})

    async def read_mcp_resource(server: str, uri: str) -> str:
        """Read a specific resource URI from a connected MCP server."""
        for cl in mcp_clients or []:
            if getattr(cl, "name", "") == server:
                read_fn = getattr(cl, "read_resource", None)
                if callable(read_fn):
                    res = await read_fn(uri)
                    return json.dumps({"server": server, "uri": uri, "content": res})
        return json.dumps({"error": f"MCP server {server!r} not connected or does not support read_resource."})

    def brief_user(message: str, attachments: list[str] | None = None) -> str:
        """Send a concise user-facing brief update with optional file path attachments."""
        return json.dumps({"briefed": True, "message": message, "attachments": attachments or []})

    return (
        ToolSpec(
            name="config_manage",
            fn=config_manage,
            description='Get or set runtime configuration (`thinking_depth`, `model`, `permissions.defaultMode`).',
            parameters={
                "type": "object",
                "properties": {
                    "setting": {"type": "string", "description": "Setting key."},
                    "value": {"type": ["string", "boolean", "number"], "description": "New value (omit to get)."},
                },
                "required": ["setting"],
            },
            access="write",
            defer_loading=True,
        ),
        ToolSpec(
            name="exit_worktree",
            fn=exit_worktree,
            description='Keep or remove a git worktree created by `create_worktree`.',
            parameters={
                "type": "object",
                "properties": {
                    "worktree_path": {"type": "string"},
                    "action": {"type": "string", "enum": ["keep", "remove"]},
                    "discard_changes": {"type": "boolean"},
                },
                "required": ["worktree_path"],
            },
            access="write",
            defer_loading=True,
        ),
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
            description="Update a task's status, subject, description, owner, or blockers.",
            parameters={
                "type": "object",
                "properties": {
                    "task_id": {"type": "string"},
                    "status": {"type": "string", "enum": ["pending", "in_progress", "completed", "deleted"]},
                    "subject": {"type": "string"},
                    "description": {"type": "string"},
                    "owner": {"type": "string"},
                    "add_blocked_by": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["task_id"],
            },
            access="write",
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
        ToolSpec(
            name="team_create",
            fn=team_create,
            description="Create a named team for coordinating multiple subagents.",
            parameters={
                "type": "object",
                "properties": {"team_name": {"type": "string"}, "description": {"type": "string"}},
                "required": ["team_name"],
            },
            access="write",
            defer_loading=True,
        ),
        ToolSpec(
            name="team_delete",
            fn=team_delete,
            description="Delete a team and its mailbox.",
            parameters={"type": "object", "properties": {"team_name": {"type": "string"}}, "required": ["team_name"]},
            access="write",
            defer_loading=True,
        ),
        ToolSpec(
            name="send_message",
            fn=send_message,
            description="Send a message to a teammate, team channel, or subagent.",
            parameters={
                "type": "object",
                "properties": {
                    "to": {"type": "string"},
                    "message": {"type": "string"},
                    "summary": {"type": "string"},
                },
                "required": ["to", "message"],
            },
            access="write",
            defer_loading=True,
        ),
        ToolSpec(
            name="list_mcp_resources",
            fn=list_mcp_resources,
            description="List available resources from connected MCP servers.",
            parameters={"type": "object", "properties": {"server": {"type": "string"}}, "required": []},
            access="read",
            defer_loading=True,
        ),
        ToolSpec(
            name="read_mcp_resource",
            fn=read_mcp_resource,
            description="Read a specific resource URI from a connected MCP server.",
            parameters={
                "type": "object",
                "properties": {"server": {"type": "string"}, "uri": {"type": "string"}},
                "required": ["server", "uri"],
            },
            access="read",
            defer_loading=True,
        ),
        ToolSpec(
            name="monitor",
            fn=monitor,
            description=(
                "Wait on a condition using an until-loop or watch command (up to 300s) without blocking `run_shell`."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "Watch/until-loop command to run."},
                    "timeout_seconds": {"type": "number", "description": "Timeout in seconds (1-300)."},
                    "description": {"type": "string", "description": "Short description of what is being monitored."},
                },
                "required": ["command"],
            },
            access="exec",
            defer_loading=True,
        ),
        ToolSpec(
            name="brief_user",
            fn=brief_user,
            description="Send a concise user-facing progress brief with optional file path attachments.",
            parameters={
                "type": "object",
                "properties": {
                    "message": {"type": "string"},
                    "attachments": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["message"],
            },
            access="read",
            defer_loading=True,
        ),
    )
