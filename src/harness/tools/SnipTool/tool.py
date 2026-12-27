# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/tools/SnipTool/tool.py - SnipTool (`snip_context`).

"""Explicitly prune noisy old turns from session history while keeping recent turns intact."""

from __future__ import annotations

import json
from typing import Any

from ...context.context import estimate_tokens
from ...core.types import Message, Role
from ..base import ToolSpec


def make_snip_tool(
    *,
    runtime: Any = None,
    session_id: str = "default",
) -> ToolSpec:
    def snip_context(keep_recent: int = 6, reason: str = "") -> str:
        """Snip older turns from session history, retaining system messages + the last `keep_recent` messages."""
        mem_mgr = getattr(runtime, "_memory_manager", None) if runtime is not None else None
        if mem_mgr is None:
            return json.dumps({"snipped": False, "error": "Session storage is disabled."})
        msgs = mem_mgr.recent_session_messages(session_id=session_id, limit=500)
        keep = max(2, min(int(keep_recent), 40))
        if len(msgs) <= keep + 1:
            return json.dumps({"snipped": False, "removed_messages": 0, "reason": "History already compact."})

        before_tokens = sum(estimate_tokens(m.content or "") for m in msgs)
        tail = msgs[-keep:]
        while tail and tail[0].role == Role.TOOL:
            tail = tail[1:]
        removed = len(msgs) - len(tail)
        marker = Message(
            role=Role.USER,
            content=f"[Context Snipped: removed {removed} earlier messages{f' ({reason})' if reason else ''}]",
        )
        new_msgs = [marker, *tail]
        after_tokens = sum(estimate_tokens(m.content or "") for m in new_msgs)

        mem_mgr.revert_to_user_turn(session_id=session_id, user_turn_index=0)
        scoped = mem_mgr.scope(agent_id="default", session_id=session_id)
        for m in new_msgs:
            scoped.append_session_message(m)

        return json.dumps({
            "snipped": True,
            "removed_messages": removed,
            "remaining_messages": len(new_msgs),
            "tokens_saved": max(0, before_tokens - after_tokens),
        })

    return ToolSpec(
        name="snip_context",
        fn=snip_context,
        description="Snip older noisy turns from the session transcript, preserving the most recent `keep_recent` messages.",
        parameters={
            "type": "object",
            "properties": {
                "keep_recent": {"type": "integer", "description": "Number of recent messages to keep (default 6)."},
                "reason": {"type": "string", "description": "Optional note recorded at the snip boundary."},
            },
            "required": [],
        },
        access="write",
        defer_loading=True,
    )
