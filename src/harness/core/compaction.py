# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/core/compaction.py - Token-meter-triggered context compaction plugin (inspired by deepseek-harness).

"""Token-meter-triggered context compaction plugin (inspired by deepseek-harness).

Attaches to `agent/pre-step` via `PluginHost` waterfall and compacts older
non-system messages into a single bounded summary message once estimated tokens
exceed `max_tokens`.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from .context import estimate_tokens
from .plugins import Disposer, PluginHost
from .types import Message, Role


class ContextCompactor:
    """Bounded O(M) message compaction preserving system head and recent turns."""

    __slots__ = ("max_tokens", "keep_recent", "summary_chars", "compaction_count")

    def __init__(
        self,
        *,
        max_tokens: int = 4_000,
        keep_recent: int = 6,
        summary_chars: int = 800,
    ) -> None:
        self.max_tokens = max_tokens
        self.keep_recent = max(1, keep_recent)
        self.summary_chars = summary_chars
        self.compaction_count = 0

    def compact(self, messages: list[Message]) -> list[Message]:
        """Compact `messages` in-place order if estimated tokens exceed `max_tokens`."""
        total = sum(estimate_tokens(m.content) for m in messages)
        if total <= self.max_tokens:
            return messages

        system_head: list[Message] = []
        body: list[Message] = []
        for m in messages:
            if m.role == Role.SYSTEM and not body:
                system_head.append(m)
            else:
                body.append(m)

        if len(body) <= self.keep_recent:
            return messages

        older = body[: -self.keep_recent]
        recent = body[-self.keep_recent :]

        snippets: list[str] = []
        used = 0
        for m in older:
            piece = f"{m.role}: {m.content.strip().replace(chr(10), ' ')[:120]}"
            if used + len(piece) > self.summary_chars:
                break
            snippets.append(piece)
            used += len(piece)

        summary_text = (
            f"[Compacted {len(older)} earlier messages]\n" + "\n".join(snippets)
        )
        self.compaction_count += 1
        return [*system_head, Message(role=Role.SYSTEM, content=summary_text), *recent]

    def attach(self, plugins: PluginHost, *, priority: int = 50) -> Disposer:
        """Mount onto a Runtime's PluginHost `agent/pre-step` waterfall."""

        async def _hook(messages: list[Message], nxt: Callable[[Any], Any]) -> Any:
            return await nxt(self.compact(messages))

        return plugins.hook("agent/pre-step", _hook, priority=priority)
