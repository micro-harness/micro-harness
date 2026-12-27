# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/tools/PlanModeTool/tool.py - PlanModeTool (`enter_plan_mode`, `exit_plan_mode`).

"""Read-only exploration / planning mode lifecycle tools (`enter_plan_mode`, `exit_plan_mode`)."""

from __future__ import annotations

from typing import Any

from ..base import ToolSpec


def make_plan_mode_tools(
    *,
    runtime: Any = None,
    session_id: str = "default",
) -> tuple[ToolSpec, ...]:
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

    return (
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
    )
