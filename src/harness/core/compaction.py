# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/core/compaction.py - Token-meter-triggered context compaction plugin.

"""Token-meter-triggered context compaction plugin.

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

from dataclasses import dataclass
import re
import time

MAX_OUTPUT_TOKENS_FOR_SUMMARY = 20_000

STRUCTURED_COMPACT_PROMPT = """\
CRITICAL: Respond with TEXT ONLY. Do NOT call any tools.
Wrap your drafting in <analysis> tags, then output a <summary> block covering:
1. Primary Request and Intent
2. Key Technical Concepts
3. Files and Code Sections (exact paths, signatures, edits)
4. Errors and Fixes (including user feedback)
5. Problem Solving
6. All User Messages (non-tool-result)
7. Pending Tasks
8. Current Work
9. Optional Next Step (verbatim quote of where work left off)
"""


def format_compact_summary(raw: str) -> str:
    """Strip <analysis> drafting scratchpad and extract <summary>."""
    cleaned = re.sub(r"<analysis>[\s\S]*?</analysis>", "", raw, flags=re.IGNORECASE).strip()
    m = re.search(r"<summary>([\s\S]*?)</summary>", cleaned, flags=re.IGNORECASE)
    return m.group(1).strip() if m else cleaned


@dataclass(slots=True)
class TimeBasedMCConfig:
    """Configuration for time-based microcompact."""

    enabled: bool = False
    gap_threshold_minutes: int = 60
    keep_recent: int = 5


def should_run_time_based_mc(
    last_assistant_ts: float | None,
    config: TimeBasedMCConfig,
    *,
    now: float | None = None,
) -> bool:
    if not config.enabled or last_assistant_ts is None:
        return False
    cur = time.time() if now is None else now
    return (cur - last_assistant_ts) >= max(1, config.gap_threshold_minutes) * 60.0


def get_effective_context_window_size(context_window: int, max_output_tokens: int = MAX_OUTPUT_TOKENS_FOR_SUMMARY) -> int:
    """Compute effective context window reserving output headroom."""
    reserved = min(max(0, int(max_output_tokens)), MAX_OUTPUT_TOKENS_FOR_SUMMARY)
    return max(1024, int(context_window) - reserved)


def calculate_token_warning_state(total_tokens: int, effective_window: int) -> dict[str, Any]:
    """Compute warning, error, and auto-compact threshold flags."""
    auto_compact_threshold = max(512, effective_window - 13_000)
    warning_threshold = max(512, effective_window - 20_000)
    pct_left = max(0, round(((auto_compact_threshold - total_tokens) / max(1, auto_compact_threshold)) * 100))
    return {
        "percent_left": pct_left,
        "is_above_warning_threshold": total_tokens >= warning_threshold,
        "is_above_error_threshold": total_tokens >= warning_threshold,
        "is_above_auto_compact_threshold": total_tokens >= auto_compact_threshold,
    }


def _extract_referenced_files(messages: list[Message], limit: int = 8) -> list[str]:
    seen: list[str] = []
    for m in reversed(messages):
        for tc in getattr(m, "tool_calls", ()) or ():
            if tc.name in ("read_file", "edit_file", "write_file", "multi_edit"):
                p = str((tc.arguments or {}).get("path") or (tc.arguments or {}).get("file_path") or "").strip()
                if p and p not in seen:
                    seen.append(p)
                    if len(seen) >= limit:
                        return list(reversed(seen))
    return list(reversed(seen))


def build_post_compact_messages(
    summary_text: str,
    recent: list[Message],
    *,
    referenced_files: list[str] | None = None,
) -> list[Message]:
    """Build post-compaction messages with compact boundary marker and file references."""
    body = f"[Compact Boundary]\n{summary_text}"
    if referenced_files:
        body += "\n\n[Compact File References]\n" + "\n".join(f"- {p}" for p in referenced_files)
    boundary = Message(role=Role.SYSTEM, content=body)
    return [boundary, *recent]


async def auto_compact_with_model(
    model: Any,
    messages: list[Message],
    *,
    keep_recent: int = 6,
    fallback_compactor: ContextCompactor | None = None,
) -> list[Message]:
    """Summarize older messages using `STRUCTURED_COMPACT_PROMPT` and fall back safely."""
    system_head: list[Message] = []
    body: list[Message] = []
    for m in messages:
        if m.role == Role.SYSTEM and not body:
            system_head.append(m)
        else:
            body.append(m)
    if len(body) <= keep_recent:
        return messages
    older = body[:-keep_recent]
    recent = body[-keep_recent:]
    transcript = "\n".join(f"{m.role}: {m.content[:2000]}" for m in older)[-60000:]
    try:
        chunks: list[str] = []
        async for ch in model.stream(
            [
                Message(role=Role.SYSTEM, content=STRUCTURED_COMPACT_PROMPT),
                Message(role=Role.USER, content=transcript),
            ],
            tools=None,
        ):
            if getattr(ch, "delta", ""):
                chunks.append(ch.delta)
        summary = format_compact_summary("".join(chunks))
        if summary:
            if fallback_compactor is not None:
                fallback_compactor.compaction_count += 1
                fallback_compactor.consecutive_failures = 0
            refs = _extract_referenced_files(older)
            return [*system_head, *build_post_compact_messages(summary, recent, referenced_files=refs)]
    except Exception:
        if fallback_compactor is not None:
            fallback_compactor.consecutive_failures += 1
    if fallback_compactor is not None:
        return fallback_compactor.compact(messages)
    return messages


class ContextCompactor:
    """Bounded O(M) message compaction preserving system head and recent turns."""

    __slots__ = ("max_tokens", "keep_recent", "summary_chars", "compaction_count", "consecutive_failures", "max_consecutive_failures")

    def __init__(
        self,
        *,
        max_tokens: int = 4_000,
        keep_recent: int = 6,
        summary_chars: int = 800,
        max_consecutive_failures: int = 3,
    ) -> None:
        self.max_tokens = max_tokens
        self.keep_recent = max(1, keep_recent)
        self.summary_chars = summary_chars
        self.compaction_count = 0
        self.consecutive_failures = 0
        self.max_consecutive_failures = max(1, max_consecutive_failures)

    def compact(self, messages: list[Message]) -> list[Message]:
        """Compact `messages` in-place order if estimated tokens exceed `max_tokens`."""
        if self.consecutive_failures >= self.max_consecutive_failures:
            return messages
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
        self.consecutive_failures = 0
        return [*system_head, *build_post_compact_messages(summary_text, recent)]

    def attach(self, plugins: PluginHost, *, priority: int = 50) -> Disposer:
        """Mount onto a Runtime's PluginHost `agent/pre-step` waterfall."""

        async def _hook(messages: list[Message], nxt: Callable[[Any], Any]) -> Any:
            return await nxt(self.compact(messages))

        return plugins.hook("agent/pre-step", _hook, priority=priority)
