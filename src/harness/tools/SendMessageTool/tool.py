# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/tools/SendMessageTool/tool.py - SendMessageTool (`send_message`).

"""Teammate messaging, `*` broadcast, live subagent steering, and shutdown request tool (`send_message`)."""

from __future__ import annotations

import json
import time
import uuid
from typing import Any

from ...core.types import StreamEvent
from ..base import ToolSpec
from ..shared.state import _MAILBOX


def make_send_message_tool(
    *,
    runtime: Any = None,
    session_id: str = "default",
) -> ToolSpec:
    async def send_message(to: str, message: str, summary: str = "", msg_type: str = "message") -> str:
        """Send a message to a teammate, broadcast (`*`), or steer a live subagent."""
        target = to.strip()
        entry = {
            "to": target,
            "type": (msg_type or "message").strip(),
            "message": message,
            "summary": summary or message[:60],
            "ts": time.time(),
        }
        _MAILBOX.setdefault(target, []).append(entry)
        steered_targets: list[str] = []
        if runtime is not None:
            delegator = getattr(runtime, "_delegators", {}).get(session_id)
            if delegator is not None:
                for h in getattr(delegator, "handles", {}).values():
                    if target == "*" or target in (h.task_id, h.agent_id, h.label, h.session_id):
                        if msg_type == "shutdown_request":
                            await delegator.interrupt(h.task_id, reason=message or "Shutdown requested")
                        else:
                            runtime.steer_session(h.session_id, message)
                        steered_targets.append(h.task_id)
                        if target != "*":
                            break
            if getattr(runtime, "event_bus", None) is not None:
                await runtime.event_bus.emit(
                    StreamEvent(
                        type="team.message",
                        run_id=f"msg_{uuid.uuid4().hex[:8]}",
                        agent_id="team",
                        session_id=session_id,
                        data={**entry, "steered_targets": steered_targets},
                        durable=True,
                    )
                )
        return json.dumps({
            "sent": True,
            "to": target,
            "type": entry["type"],
            "steered": bool(steered_targets),
            "steered_targets": steered_targets,
            "summary": entry["summary"],
        })

    return ToolSpec(
        name="send_message",
        fn=send_message,
        description="Send a message to a teammate, broadcast (`*`), steer a live subagent, or send a `shutdown_request`.",
        parameters={
            "type": "object",
            "properties": {
                "to": {"type": "string"},
                "message": {"type": "string"},
                "summary": {"type": "string"},
                "msg_type": {"type": "string", "enum": ["message", "shutdown_request"]},
            },
            "required": ["to", "message"],
        },
        access="write",
        defer_loading=True,
    )
