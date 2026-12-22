# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/core/guards.py - Advisory repeat-tool-call loop guard adapted from deepseek-harness/packages/guard/repeat-tool-reminder.

"""Advisory repeat-tool-call loop guard adapted from deepseek-harness/packages/guard/repeat-tool-reminder.

Tracks consecutive identical `(tool_name, canonical_args)` calls per session.
Never vetoes calls; emits a durable `context.injection` reminder (`source: "repeat-tool-reminder"`)
escalating from gentle to detailed at configured thresholds (default `(3, 5, 8)`).
"""

from __future__ import annotations

from dataclasses import dataclass
import json
from typing import Any

from .events import EventBus
from .types import StreamEvent, ToolCall

_GENTLE_REMINDER = (
    "You are repeating the exact same tool call with identical arguments. "
    "Carefully analyze the previous result before calling again: if the task is "
    "not complete, try a different approach or different arguments instead of "
    "repeating the call."
)


@dataclass(slots=True)
class _ChainState:
    last_key: str = ""
    count: int = 0


class RepeatToolGuard:
    """Per-session consecutive identical tool-call detector."""

    name = "repeat-tool-reminder"

    def __init__(
        self,
        *,
        thresholds: tuple[int, ...] = (3, 5, 8),
        arguments_preview_chars: int = 500,
    ) -> None:
        if not thresholds or any(not isinstance(t, int) or t < 2 for t in thresholds):
            raise ValueError(f"thresholds must contain integers >= 2, got {thresholds!r}")
        self.thresholds = tuple(sorted(set(thresholds)))
        self.arguments_preview_chars = max(64, arguments_preview_chars)
        self._sessions: dict[str, _ChainState] = {}

    def observe(self, session_id: str, call: ToolCall) -> dict[str, Any] | None:
        canonical = json.dumps(call.arguments, sort_keys=True, separators=(",", ":"))
        key = f"{call.name}:{canonical}"
        state = self._sessions.setdefault(session_id, _ChainState())
        if state.last_key == key:
            state.count += 1
        else:
            state.last_key = key
            state.count = 1

        if state.count not in self.thresholds:
            return None

        if state.count == self.thresholds[0]:
            text = _GENTLE_REMINDER
        else:
            preview = canonical[: self.arguments_preview_chars]
            if len(canonical) > self.arguments_preview_chars:
                preview += "... [truncated]"
            text = (
                "Repeated tool call detected:\n"
                f"- tool: {call.name}\n"
                f"- consecutive_calls: {state.count}\n"
                f"- arguments: {preview}\n"
                "The repeated calls are not making progress. Try a different approach."
            )

        return {
            "source": "repeat-tool-reminder",
            "form": "snapshot",
            "supersedes_earlier": True,
            "tool": call.name,
            "consecutive_calls": state.count,
            "sections": [{"name": "repeat-tool-reminder", "text": text}],
            "text": text,
            "framed_text": f"<system-reminder>\n{text}\n</system-reminder>",
        }

    async def observe_and_emit(
        self,
        *,
        event_bus: EventBus,
        run_id: str,
        agent_id: str,
        session_id: str,
        call: ToolCall,
    ) -> dict[str, Any] | None:
        payload = self.observe(session_id, call)
        if payload is None:
            return None
        await event_bus.emit(
            StreamEvent(
                type="context.injection",
                run_id=run_id,
                agent_id=agent_id,
                session_id=session_id,
                data={
                    "source": payload["source"],
                    "form": payload["form"],
                    "supersedes_earlier": payload["supersedes_earlier"],
                    "tool": payload["tool"],
                    "consecutive_calls": payload["consecutive_calls"],
                    "sections": payload["sections"],
                },
                durable=True,
            )
        )
        return payload
