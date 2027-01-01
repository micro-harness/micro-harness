# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/tools/PlanModeTool/tool.py - PlanModeTool (`enter_plan_mode`, `exit_plan_mode`).

"""Read-only exploration / planning mode lifecycle tools (`enter_plan_mode`, `exit_plan_mode`)."""

from __future__ import annotations

import uuid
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
            from ...core.types import StreamEvent

            await runtime.event_bus.emit(
                StreamEvent(
                    type="plan.mode",
                    run_id="",
                    agent_id="",
                    session_id=session_id,
                    data={"active": True, "reason": reason},
                    durable=True,
                )
            )
        return (
            f"Entered Plan Mode (read-only). Reason: {reason or 'designing plan'}. "
            "Explore with read-only tools only, then call `exit_plan_mode(plan_summary=...)` for user approval before editing."
        )

    async def exit_plan_mode(plan_summary: str = "") -> str:
        """Submit the implementation plan for user approval and restore workspace-write permissions."""
        if runtime is not None:
            from ...core.types import StreamEvent
            from ...security.approval import wait_for_approval
            from ..AskUserQuestionTool.tool import _INTERACTIVE_MODE

            if _INTERACTIVE_MODE:
                pid = f"plan_{uuid.uuid4().hex[:10]}"
                await runtime.event_bus.emit(
                    StreamEvent(
                        type="approval.requested",
                        run_id="",
                        agent_id="",
                        session_id=session_id,
                        data={
                            "call_id": pid,
                            "tool": "exit_plan_mode",
                            "access": "plan",
                            "args": {"plan": plan_summary},
                        },
                        durable=True,
                    )
                )
                approved = await wait_for_approval(pid, timeout_s=300.0)
                await runtime.event_bus.emit(
                    StreamEvent(
                        type="approval.resolved",
                        run_id="",
                        agent_id="",
                        session_id=session_id,
                        data={"call_id": pid, "tool": "exit_plan_mode", "approved": bool(approved)},
                        durable=True,
                    )
                )
                if not approved:
                    return "Plan rejected by user. Stay in Plan Mode (read-only) and revise your plan."

            await runtime.set_permission_mode(session_id, "workspace-write")
            await runtime.event_bus.emit(
                StreamEvent(
                    type="plan.mode",
                    run_id="",
                    agent_id="",
                    session_id=session_id,
                    data={"active": False},
                    durable=True,
                )
            )
        return f"Plan approved. Exited Plan Mode (workspace-write). Plan ready: {plan_summary[:200]}"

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
            description="Submit your final plan for user approval and restore workspace-write permissions to begin implementation.",
            parameters={"type": "object", "properties": {"plan_summary": {"type": "string"}}, "required": ["plan_summary"]},
            access="read",
            defer_loading=True,
        ),
    )
