# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/context/context_inspect.py - Per-category context token breakdown for `/context`.

"""Per-category context usage analyzer and Markdown formatter (`/context`)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .prompts import DEFAULT_SYSTEM_PROMPT
from ..services.session_memory import is_session_memory_empty, load_session_memory, rough_token_count


@dataclass(slots=True)
class ContextCategory:
    name: str
    tokens: int
    percentage: float


@dataclass(slots=True)
class ContextUsageReport:
    model: str
    total_tokens: int
    max_tokens: int
    percentage: float
    categories: list[ContextCategory]


def _format_tokens(n: int) -> str:
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if n >= 1_000:
        return f"{n / 1_000:.1f}k"
    return str(n)


def analyze_context_usage(
    runtime: Any,
    *,
    session_id: str,
    model_id: str,
    max_tokens: int = 128_000,
) -> ContextUsageReport:
    """Compute per-category token estimates mirroring what the model receives on the next turn."""
    sys_tokens = rough_token_count(DEFAULT_SYSTEM_PROMPT)

    # Active vs deferred tool schemas (rough estimate from custom + built-in count)
    custom_tools = getattr(runtime, "_custom_tools", {}) or {}
    core_tool_tokens = 1800 + sum(rough_token_count(str(getattr(t, "description", ""))) + 60 for t in custom_tools.values())
    deferred_tool_tokens = 260  # only names/one-liners are injected before tool_search

    # MEMORY.md
    mem_tokens = 0
    try:
        from ..tools.memory_tools import load_auto_memory_context

        mem_ctx = load_auto_memory_context(
            storage_dir=getattr(runtime, "_storage_path", None),
            workspace_root=getattr(runtime, "_workspace_root", None),
        )
        mem_tokens = rough_token_count(mem_ctx)
    except Exception:
        pass

    # SessionMemory
    sm_tokens = 0
    try:
        sm = load_session_memory(getattr(runtime, "_storage_path", None), session_id)
        if not is_session_memory_empty(sm):
            sm_tokens = rough_token_count(sm)
    except Exception:
        pass

    # Conversation messages
    msg_tokens = 0
    if getattr(runtime, "_memory_manager", None) is not None:
        msgs = runtime._memory_manager.recent_session_messages(session_id=session_id, limit=400)
        for m in msgs:
            msg_tokens += rough_token_count(m.content or "") + 6

    raw_max = max(1, int(max_tokens or 128_000))
    used = sys_tokens + core_tool_tokens + deferred_tool_tokens + mem_tokens + sm_tokens + msg_tokens
    free = max(0, raw_max - used)

    rows = [
        ("System prompt", sys_tokens),
        ("Core tools", core_tool_tokens),
        ("Deferred tools index", deferred_tool_tokens),
        ("MEMORY.md", mem_tokens),
        ("Session memory", sm_tokens),
        ("Messages", msg_tokens),
        ("Free space", free),
    ]
    categories = [
        ContextCategory(name=name, tokens=toks, percentage=round((toks / raw_max) * 100.0, 1))
        for name, toks in rows
    ]
    pct = round(min(100.0, (used / raw_max) * 100.0), 1)
    return ContextUsageReport(
        model=model_id,
        total_tokens=used,
        max_tokens=raw_max,
        percentage=pct,
        categories=categories,
    )


def format_context_markdown(report: ContextUsageReport) -> str:
    """Render a clean Markdown table matching the `/context` command output."""
    lines = [
        "## Context Usage",
        "",
        f"**Model:** `{report.model}`",
        f"**Tokens:** {_format_tokens(report.total_tokens)} / {_format_tokens(report.max_tokens)} ({report.percentage}%)",
        "",
        "| Category | Tokens | Percentage |",
        "| :--- | ---: | ---: |",
    ]
    for cat in report.categories:
        lines.append(f"| {cat.name} | {_format_tokens(cat.tokens)} | {cat.percentage:.1f}% |")
    return "\n".join(lines)
