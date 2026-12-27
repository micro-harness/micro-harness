# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/tools/SleepTool/tool.py - SleepTool (`schedule_wakeup`, `sleep_wait`).

"""Non-blocking background wakeup scheduling (`schedule_wakeup`) and short async wait (`sleep_wait`)."""

from __future__ import annotations

import asyncio
from typing import Any

from ..base import ToolSpec


def make_sleep_tools(
    *,
    runtime: Any = None,
    session_id: str = "default",
) -> tuple[ToolSpec, ...]:
    async def schedule_wakeup(delay_seconds: float = 60.0, prompt: str = "", reason: str = "") -> str:
        """Schedule a non-blocking background wakeup that fires a new turn in this session."""
        if runtime is not None and hasattr(runtime, "schedule_session_wakeup"):
            info = runtime.schedule_session_wakeup(
                session_id or "default",
                delay_seconds=delay_seconds,
                prompt=prompt,
                reason=reason,
            )
            return str(info["message"])
        dur = max(0.1, min(float(delay_seconds), 30.0))
        await asyncio.sleep(dur)
        return f"Wakeup triggered after {dur:.1f}s (reason: {reason or prompt or 'scheduled resume'})."

    async def sleep_wait(seconds: float = 2.0) -> str:
        """Pause execution for up to 60 seconds without spawning a shell process."""
        dur = max(0.05, min(float(seconds), 60.0))
        await asyncio.sleep(dur)
        return f"Slept {dur:.2f}s"

    return (
        ToolSpec(
            name="schedule_wakeup",
            fn=schedule_wakeup,
            description=(
                "Schedule a non-blocking background wakeup or reminder (1 to 3600 seconds) that fires back into this session.\n\n"
                "Returns IMMEDIATELY — write any confirmation to the user as normal response text and end your turn. "
                "When the timer expires, `prompt` will be delivered as a wakeup turn in this session. "
                "Use this for reminders (e.g. 'remind me in 5 minutes'), WAF cooldowns, CI checks, or deploys. "
                "Do NOT use this to poll background subagents — you are notified automatically."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "delay_seconds": {"type": "number", "description": "Seconds until wakeup fires (1 to 3600)."},
                    "prompt": {"type": "string", "description": "Exact instruction/reminder prompt to deliver when the wakeup fires."},
                    "reason": {"type": "string", "description": "Short reason for scheduling this wakeup."},
                },
                "required": ["delay_seconds"],
            },
            access="read",
            defer_loading=False,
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
