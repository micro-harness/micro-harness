# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/tools/extra_tools.py - Additional harness tools (PlanMode, NotebookEdit, Sleep).

"""Additional harness tools (`enter_plan_mode`, `exit_plan_mode`, `notebook_edit`, `sleep_wait`)."""

from __future__ import annotations

import asyncio
import json
import pathlib
from typing import Any

from .base import ToolSpec


def make_extra_tools(
    workspace_root: pathlib.Path,
    *,
    runtime: Any = None,
    session_id: str = "default",
) -> tuple[ToolSpec, ...]:
    """Expose `enter_plan_mode`, `exit_plan_mode`, `notebook_edit`, and `sleep_wait`."""
    root = workspace_root.resolve()

    async def enter_plan_mode(reason: str = "") -> str:
        """Switch session to Read-Only exploration mode while designing an implementation plan."""
        if runtime is not None:
            await runtime.set_permission_mode(session_id, "read-only")
        return f"Entered Plan Mode (read-only). Reason: {reason or 'designing plan'}"

    async def exit_plan_mode(plan_summary: str = "") -> str:
        """Exit Plan Mode (restore workspace-write) after presenting the plan."""
        if runtime is not None:
            await runtime.set_permission_mode(session_id, "workspace-write")
        return f"Exited Plan Mode (workspace-write). Plan ready: {plan_summary[:200]}"

    def notebook_edit(
        notebook_path: str,
        cell_index: int,
        new_source: str,
        edit_mode: str = "replace",
        cell_type: str = "code",
    ) -> str:
        """Edit, insert, or delete a cell in a `.ipynb` Jupyter notebook."""
        cand = pathlib.Path(notebook_path)
        fpath = cand.resolve() if cand.is_absolute() else (root / cand).resolve()
        if not fpath.is_file():
            return f"ERROR: Notebook not found: {notebook_path}"
        data = json.loads(fpath.read_text(encoding="utf-8"))
        cells = data.get("cells")
        if not isinstance(cells, list):
            return "ERROR: Invalid .ipynb structure (missing cells list)."
        mode = (edit_mode or "replace").strip().lower()
        idx = int(cell_index)
        if mode == "delete":
            if idx < 0 or idx >= len(cells):
                return f"ERROR: cell_index {idx} out of range (0..{len(cells) - 1})."
            cells.pop(idx)
        elif mode == "insert":
            cell = {"cell_type": cell_type, "metadata": {}, "source": new_source.splitlines(keepends=True)}
            if cell_type == "code":
                cell["execution_count"] = None
                cell["outputs"] = []
            cells.insert(max(0, min(idx, len(cells))), cell)
        else:
            if idx < 0 or idx >= len(cells):
                return f"ERROR: cell_index {idx} out of range (0..{len(cells) - 1})."
            cells[idx]["source"] = new_source.splitlines(keepends=True)
        fpath.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
        return f"Notebook updated ({mode} cell {idx}) at {fpath}"

    async def sleep_wait(seconds: float = 2.0) -> str:
        """Pause execution for up to 60 seconds without spawning a shell process."""
        dur = max(0.05, min(float(seconds), 60.0))
        await asyncio.sleep(dur)
        return f"Slept {dur:.2f}s"

    async def schedule_wakeup(delay_seconds: float = 60.0, reason: str = "") -> str:
        """Pause execution for a cooldown or polling interval (up to 300s), then resume."""
        dur = max(0.1, min(float(delay_seconds), 300.0))
        await asyncio.sleep(dur)
        return f"Wakeup triggered after {dur:.1f}s (reason: {reason or 'scheduled resume'}). Continue work."

    return (
        ToolSpec(
            name="schedule_wakeup",
            fn=schedule_wakeup,
            description=(
                "Schedule when to resume work after a cooldown or polling interval (up to 300s).\n\n"
                "Do NOT schedule a short wakeup to poll background subagents you started — you are notified automatically. "
                "Use this for external state (WAF cooldowns, rate limits, CI runs, deploys). "
                "Under 270s keeps the 5-minute prompt cache warm. Make `reason` one specific short sentence."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "delay_seconds": {"type": "number", "description": "Seconds to wait before resuming (0.1 to 300)."},
                    "reason": {"type": "string", "description": "Why you are pausing before the next step."},
                },
                "required": ["delay_seconds"],
            },
            access="read",
            defer_loading=False,
        ),
        ToolSpec(
            name="enter_plan_mode",
            fn=enter_plan_mode,
            description="Enter read-only Plan Mode while exploring and designing a complex change.",
            parameters={"type": "object", "properties": {"reason": {"type": "string"}}, "required": []},
            access="read",
            defer_loading=True,
        ),
        ToolSpec(
            name="exit_plan_mode",
            fn=exit_plan_mode,
            description="Exit Plan Mode and restore workspace-write permissions to begin implementation.",
            parameters={"type": "object", "properties": {"plan_summary": {"type": "string"}}, "required": []},
            access="read",
            defer_loading=True,
        ),
        ToolSpec(
            name="notebook_edit",
            fn=notebook_edit,
            description="Replace, insert, or delete a cell in a `.ipynb` Jupyter notebook.",
            parameters={
                "type": "object",
                "properties": {
                    "notebook_path": {"type": "string"},
                    "cell_index": {"type": "integer"},
                    "new_source": {"type": "string"},
                    "edit_mode": {"type": "string", "enum": ["replace", "insert", "delete"]},
                    "cell_type": {"type": "string", "enum": ["code", "markdown"]},
                },
                "required": ["notebook_path", "cell_index", "new_source"],
            },
            access="write",
            defer_loading=True,
        ),
        ToolSpec(
            name="sleep_wait",
            fn=sleep_wait,
            description="Async sleep (up to 60s) for waiting on background jobs without spawning a shell.",
            parameters={"type": "object", "properties": {"seconds": {"type": "number"}}, "required": ["seconds"]},
            access="read",
            defer_loading=True,
        ),
    )
