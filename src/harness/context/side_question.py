# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/context/side_question.py - Ephemeral `/btw` side question over active session context.

"""Ephemeral `/btw` side questions sharing conversation context without mutating main history."""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any

from ..core.types import Message, Role, Usage

_BTW_PATTERN = re.compile(r"^/btw\b", re.IGNORECASE)


def find_btw_trigger_positions(text: str) -> list[dict[str, Any]]:
    """Return start/end positions of a leading `/btw` trigger for UI highlighting."""
    m = _BTW_PATTERN.match(text or "")
    if not m:
        return []
    return [{"word": m.group(0), "start": m.start(), "end": m.end()}]


def wrap_side_question_prompt(question: str) -> str:
    return (
        "<system-reminder>This is a side question from the user. You must answer this question directly in a single response.\n\n"
        "IMPORTANT CONTEXT:\n"
        "- You are a separate, lightweight agent spawned to answer this one question\n"
        "- The main agent is NOT interrupted - it continues working independently in the background\n"
        "- You share the conversation context but are a completely separate instance\n"
        '- Do NOT reference being interrupted or what you were "previously doing" - that framing is incorrect\n\n'
        "CRITICAL CONSTRAINTS:\n"
        "- You have NO tools available - you cannot read files, run commands, search, or take any actions\n"
        "- This is a one-off response - there will be no follow-up turns\n"
        "- You can ONLY provide information based on what you already know from the conversation context\n"
        '- NEVER say things like "Let me try...", "I\'ll now...", "Let me check...", or promise to take any action\n'
        "- If you don't know the answer, say so - do not offer to look it up or investigate\n\n"
        "Simply answer the question with the information you have.</system-reminder>\n\n"
        f"{question.strip()}"
    )


@dataclass(slots=True)
class SideQuestionResult:
    question: str
    response: str
    usage: Usage


async def run_side_question(
    provider: Any,
    history: list[Message],
    question: str,
    *,
    system_prompt: str = "",
) -> SideQuestionResult:
    """Answer a single-turn side question with zero tool calls and zero mutation of `history`."""
    q = (question or "").strip()
    if not q:
        return SideQuestionResult(question="", response="Usage: /btw <quick question>", usage=Usage())

    msgs: list[Message] = []
    if system_prompt and not any(m.role == Role.SYSTEM for m in history):
        msgs.append(Message(role=Role.SYSTEM, content=system_prompt))
    msgs.extend(history)
    msgs.append(Message(role=Role.USER, content=wrap_side_question_prompt(q)))

    chunks: list[str] = []
    usage = Usage()
    try:
        async for ch in provider.stream(msgs, tools=None):
            if getattr(ch, "delta", None):
                chunks.append(str(ch.delta))
            if getattr(ch, "usage", None) is not None:
                usage = ch.usage
            if getattr(ch, "tool_calls", None):
                tname = ch.tool_calls[0].name if ch.tool_calls else "a tool"
                if not chunks:
                    return SideQuestionResult(
                        question=q,
                        response=f"(The model tried to call `{tname}` instead of answering directly. Ask in the main conversation instead.)",
                        usage=usage,
                    )
    except Exception as exc:
        return SideQuestionResult(question=q, response=f"(Side question error: {exc})", usage=usage)

    text = "".join(chunks).strip()
    if not text:
        text = "(No response received.)"
    return SideQuestionResult(question=q, response=text, usage=usage)
