# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/core/session_title.py - Automatic session title generation adapted from deepseek-harness `session-title`.

"""Automatic session title generation adapted from deepseek-harness `session-title`.

Matches dsh-base defaults:
- Fallback title from first prompt: <= 5 words / 40 bytes.
- Max title bytes: 80.
- Optional async LLM title upgrade emitting durable `session.title` event.
"""

from __future__ import annotations

import re
from typing import Any

from .types import Message, Role

_WS_RE = re.compile(r"\s+")


def _clip_bytes(text: str, max_bytes: int) -> str:
    encoded = text.encode("utf-8")
    if len(encoded) <= max_bytes:
        return text
    return encoded[:max_bytes].decode("utf-8", errors="ignore").rstrip()


def derive_fallback_title(
    prompt: str,
    *,
    max_words: int = 5,
    max_bytes: int = 40,
) -> str:
    cleaned = _WS_RE.sub(" ", prompt.strip())
    if not cleaned:
        return "New session"
    words = cleaned.split(" ")[: max(1, max_words)]
    title = " ".join(words).rstrip(".,;:!?")
    return _clip_bytes(title, max_bytes) or "New session"


async def generate_llm_title(
    prompt: str,
    provider: Any,
    *,
    target_words: int = 5,
    max_title_bytes: int = 80,
) -> str:
    fallback = derive_fallback_title(prompt, max_words=target_words, max_bytes=max_title_bytes)
    msgs = [
        Message(
            role=Role.SYSTEM,
            content=f"Generate a concise title of at most {target_words} words for the user prompt. Reply with ONLY the title, no quotes or punctuation.",
        ),
        Message(role=Role.USER, content=prompt[:4096]),
    ]
    try:
        resp = await provider.complete(msgs, max_tokens=128)
        raw = _WS_RE.sub(" ", resp.content.strip()).strip('"\'').rstrip(".")
        if not raw:
            return fallback
        return _clip_bytes(raw, max_title_bytes)
    except Exception:
        return fallback
