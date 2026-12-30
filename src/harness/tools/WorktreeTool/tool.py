# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/tools/WorktreeTool/tool.py - WorktreeTool (`create_worktree`, `exit_worktree`).

"""Git worktree lifecycle tools (`create_worktree`, `exit_worktree`)."""

from __future__ import annotations

import json
import pathlib
import re
import subprocess

from ..base import ToolSpec


def make_create_worktree_tool(workspace_root: pathlib.Path) -> ToolSpec:
    root = workspace_root.resolve()

    def create_worktree(branch_name: str, base_ref: str = "HEAD") -> str:
        """Create an isolated git worktree under `.zeroharness_data/worktrees/<branch>`."""
        clean = re.sub(r"[^A-Za-z0-9_.-]+", "-", (branch_name or "").strip()).strip("-")
        if not clean:
            return "ERROR: branch_name is required."
        from ...core.paths import worktrees_dir
        from ...core.subproc import win_no_window_kwargs

        wt_dir = worktrees_dir(root) / clean
        wt_dir.parent.mkdir(parents=True, exist_ok=True)

        proc = subprocess.run(
            ["git", "worktree", "add", "-b", clean, str(wt_dir), base_ref or "HEAD"],
            cwd=str(root),
            capture_output=True,
            text=True,
            timeout=20.0,
            errors="replace",
            **win_no_window_kwargs(),
        )
        if proc.returncode != 0:
            return f"ERROR: git worktree add failed: {(proc.stderr or proc.stdout).strip()}"
        return f"Created worktree {wt_dir} on branch {clean}"

    return ToolSpec(
        name="create_worktree",
        fn=create_worktree,
        description="Create an isolated git worktree under .micro_harness_data/worktrees/<branch>.",
        parameters={
            "type": "object",
            "properties": {
                "branch_name": {"type": "string"},
                "base_ref": {"type": "string"},
            },
            "required": ["branch_name"],
        },
        access="write",
    )


def make_exit_worktree_tool(workspace_root: pathlib.Path) -> ToolSpec:
    root = workspace_root.resolve()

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

        from ...core.subproc import win_no_window_kwargs

        status_proc = subprocess.run(
            ["git", "status", "--short"],
            cwd=str(wt),
            capture_output=True,
            text=True,
            timeout=10.0,
            **win_no_window_kwargs(),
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
        rm_proc = subprocess.run(cmd, cwd=str(root), capture_output=True, text=True, timeout=15.0, **win_no_window_kwargs())
        if rm_proc.returncode != 0:
            return json.dumps({"success": False, "error": rm_proc.stderr.strip() or rm_proc.stdout.strip()})
        return json.dumps({"success": True, "action": "remove", "worktreePath": str(wt), "discardedFiles": len(dirty)})

    return ToolSpec(
        name="exit_worktree",
        fn=exit_worktree,
        description="Keep or remove a git worktree created by `create_worktree`.",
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
    )


def make_worktree_tools(workspace_root: pathlib.Path) -> tuple[ToolSpec, ...]:
    return (make_create_worktree_tool(workspace_root), make_exit_worktree_tool(workspace_root))
