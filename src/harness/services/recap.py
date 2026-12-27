# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/services/recap.py - Session recap on idle (`awaySummary.ts` port).

"""Session recap on idle (`away_summary` / `※ recap:`)."""

from __future__ import annotations

import inspect
from typing import Any

from ..core.types import Message, Role

RECENT_MESSAGE_WINDOW = 30


def build_away_summary_prompt(memory: str | None = None) -> str:
    """Build the exact recap prompt from `services/awaySummary.ts`."""
    memory_block = f"Session memory (broader context):\n{memory}\n\n" if memory else ""
    return (
        f"{memory_block}The user stepped away and is coming back. Write exactly 1-3 short sentences. "
        "Start by stating the high-level task — what they are building or debugging, not implementation details. "
        "Next: the concrete next step. Skip status reports and commit recaps."
    )


async def generate_away_summary(
    model: Any,
    messages: list[Message],
    *,
    memory: str | None = None,
) -> str | None:
    """Generate a concise 1-3 sentence recap for the idle recap card."""
    if not messages:
        return None
    recent = [
        Message(role=m.role, content=m.content[:1200])
        for m in messages[-RECENT_MESSAGE_WINDOW:]
        if m.role in (Role.USER, Role.ASSISTANT) and (m.content or "").strip()
    ]
    if not recent:
        return None
    recent.append(Message(role=Role.USER, content=build_away_summary_prompt(memory)))

    kwargs: dict[str, Any] = {"tools": None}
    try:
        params = inspect.signature(model.stream).parameters
        if "max_tokens" in params:
            kwargs["max_tokens"] = 256
        if "reasoning_effort" in params:
            kwargs["reasoning_effort"] = "off"
    except Exception:
        pass

    parts: list[str] = []
    try:
        async for ch in model.stream(recent, **kwargs):
            if getattr(ch, "delta", ""):
                parts.append(ch.delta)
    except Exception:
        return None
    text = "".join(parts).strip()
    return text or None
