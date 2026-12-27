# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/context/prompt_suggestion.py - Predictive next-prompt ghost text generator with strict quality filters.

"""Predictive next-prompt suggestion generator (`PromptSuggestion`)."""

from __future__ import annotations

import inspect
import re
from typing import Any

from ..core.types import Message, Role

SUGGESTION_PROMPT = """\
[SUGGESTION MODE: Suggest what the user might naturally type next into ZeroHarness.]

FIRST: Look at the user's recent messages and original request.

Your job is to predict what THEY would type - not what you think they should do.

THE TEST: Would they think "I was just about to type that"?

EXAMPLES:
User asked "fix the bug and run tests", bug is fixed -> "run the tests"
After code written -> "try it out"
Assistant offers options -> suggest the one the user would likely pick, based on conversation
Assistant asks to continue -> "yes" or "go ahead"
Task complete, obvious follow-up -> "commit this" or "push it"
After error or misunderstanding -> silence (let them assess/correct)

Be specific: "run the tests" beats "continue".

NEVER SUGGEST:
- Evaluative ("looks good", "thanks")
- Questions ("what about...?")
- Assistant-voice ("Let me...", "I'll...", "Here's...")
- New ideas they didn't ask about
- Multiple sentences

Stay silent if the next step isn't obvious from what the user said.

Format: 2-12 words, match the user's style. Or nothing.

Reply with ONLY the suggestion, no quotes or explanation."""

_EVALUATIVE_RE = re.compile(r"^(thanks|thank you|looks good|great|awesome|nice|perfect|cool|ok|okay)\b", re.I)
_ASSISTANT_VOICE_RE = re.compile(r"^(let me|i'll|i will|here's|here is|i can|would you like|shall i)\b", re.I)
_META_SILENCE_RE = re.compile(r"(\bsilence is\b|\bstay(s|ing)? silent\b|^\W*silence\W*$)", re.I)


def should_filter_suggestion(suggestion: str | None) -> bool:
    """Return True if a generated prompt suggestion should be suppressed."""
    if not suggestion:
        return True
    cleaned = suggestion.strip().strip('"').strip("'").strip()
    if not cleaned:
        return True
    lower = cleaned.lower()
    words = cleaned.split()
    if len(words) < 1 or len(words) > 15:
        return True
    if "\n" in cleaned:
        return True
    if lower in ("done", "nothing", "none", "nothing found", "nothing found."):
        return True
    if lower.startswith(("nothing to suggest", "no suggestion")):
        return True
    if _META_SILENCE_RE.search(lower):
        return True
    if _EVALUATIVE_RE.match(lower):
        return True
    if _ASSISTANT_VOICE_RE.match(lower):
        return True
    if cleaned.endswith("?"):
        return True
    return False


async def generate_prompt_suggestion(
    model: Any,
    messages: list[Message],
) -> str | None:
    """Predict a concise 2-12 word next user prompt, or return None if suppressed."""
    assistant_turns = sum(1 for m in messages if m.role == Role.ASSISTANT and (m.content or "").strip())
    if assistant_turns < 1:
        return None
    recent = [
        Message(role=m.role, content=(m.content or "")[:1200])
        for m in messages[-12:]
        if m.role in (Role.USER, Role.ASSISTANT) and (m.content or "").strip()
    ]
    if not recent:
        return None
    recent.append(Message(role=Role.USER, content=SUGGESTION_PROMPT))

    kwargs: dict[str, Any] = {"tools": None}
    try:
        params = inspect.signature(model.stream).parameters
        if "max_tokens" in params:
            kwargs["max_tokens"] = 64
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

    raw = "".join(parts).strip().strip('"').strip("'").strip()
    if should_filter_suggestion(raw):
        return None
    return raw
