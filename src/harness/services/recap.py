# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/services/recap.py - Grounded session recap on away/idle (Claude Code `awaySummary.ts` parity).

"""Grounded session recap on away/idle (`away_summary` / `※ recap:`)."""

from __future__ import annotations

import inspect
import re
from typing import Any

from ..core.types import Message, Role

RECENT_MESSAGE_WINDOW = 30

NO_TASK_RECAP = "No task is underway yet. Tell me what you'd like help with next."

_RECAP_SYSTEM_PROMPT = (
    "You write brief session recaps strictly grounded in the conversation transcript and session memory provided. "
    "NEVER invent, guess, or assume any project, backend service, API, file, bug, or task that was not explicitly "
    "mentioned in the conversation."
)


def build_away_summary_prompt(memory: str | None = None) -> str:
    """Build a strictly grounded away-summary prompt matching Claude Code's `awaySummary.ts`."""
    memory_block = f"Session memory (broader context):\n{memory}\n\n" if memory else ""
    return (
        f"{memory_block}The user stepped away and is coming back. Write 1-2 short sentences strictly based on the "
        "actual conversation above. "
        "If no concrete task, question, or work has been started yet (for example, only a greeting like 'hi' or 'yo'), "
        f"reply with exactly: {NO_TASK_RECAP} "
        "Otherwise, start by stating the high-level task — what they are building, debugging, or asking about, "
        "not implementation details — then state the concrete next step. "
        "Skip status reports and commit recaps, and never fabricate details."
    )


def _format_tool_digest(msg: Message) -> str:
    if not msg.tool_calls:
        return ""
    parts: list[str] = []
    for tc in msg.tool_calls[:6]:
        args = tc.arguments if isinstance(tc.arguments, dict) else {}
        brief = ""
        for key in ("path", "file_path", "command", "pattern", "query", "url"):
            if args.get(key):
                brief = f"({str(args[key])[:60]})"
                break
        parts.append(f"{tc.name}{brief}")
    return f"[tools: {', '.join(parts)}]"


def _clean_recap_text(raw: str) -> str:
    text = (raw or "").strip()
    # Strip accidental echoed prefix like "※ recap:" or "recap:"
    text = re.sub(r"^(?:※\s*)?recap\s*:\s*", "", text, flags=re.IGNORECASE).strip()
    # Collapse multi-line output into crisp single paragraph
    text = re.sub(r"\s*\n+\s*", " ", text).strip()
    return text


async def generate_away_summary(
    model: Any,
    messages: list[Message],
    *,
    memory: str | None = None,
) -> str | None:
    """Generate a concise, grounded 1-2 sentence recap for the away card."""
    if not messages:
        return None

    # Require at least one completed assistant turn so we don't recap failed/unanswered turns
    has_assistant = any(
        m.role == Role.ASSISTANT and ((m.content or "").strip() or bool(m.tool_calls))
        for m in messages
    )
    if not has_assistant:
        return None

    recent: list[Message] = [Message(role=Role.SYSTEM, content=_RECAP_SYSTEM_PROMPT)]
    for m in messages[-RECENT_MESSAGE_WINDOW:]:
        if m.role == Role.USER and (m.content or "").strip():
            recent.append(Message(role=Role.USER, content=(m.content or "")[:1200]))
        elif m.role == Role.ASSISTANT:
            body = (m.content or "").strip()[:1200]
            digest = _format_tool_digest(m)
            combined = f"{body}\n{digest}".strip() if (body and digest) else (body or digest)
            if combined:
                recent.append(Message(role=Role.ASSISTANT, content=combined))

    if len(recent) <= 1:
        return None

    recent.append(Message(role=Role.USER, content=build_away_summary_prompt(memory)))

    kwargs: dict[str, Any] = {"tools": None}
    try:
        params = inspect.signature(model.stream).parameters
        if "max_tokens" in params:
            kwargs["max_tokens"] = 256
        if "temperature" in params:
            kwargs["temperature"] = 0.0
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

    text = _clean_recap_text("".join(parts))
    return text or None
