# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/services/summaries.py - Concise tool-batch labels and live subagent progress summaries.

"""Concise 1-line summaries for completed tool batches (`ToolUseSummary`) and running subagents (`AgentSummary`)."""

from __future__ import annotations

import pathlib
from typing import Any

from ..core.types import Message, Role

TOOL_USE_SUMMARY_SYSTEM_PROMPT = (
    "Write a short summary label describing what these tool calls accomplished. "
    "It appears as a single-line row and truncates around 30 characters, so think git-commit-subject, not sentence.\n\n"
    "Keep the verb in past tense and the most distinctive noun. Drop articles, connectors, and long location context first.\n\n"
    "Examples:\n"
    "- Searched in auth/\n"
    "- Fixed NPE in UserService\n"
    "- Created signup endpoint\n"
    "- Read config.json\n"
    "- Ran failing tests"
)


def _deterministic_tool_summary(tools: list[dict[str, Any]]) -> str:
    """Zero-latency deterministic fallback summary for collapsed tool batches."""
    if not tools:
        return ""
    names = [str(t.get("name") or "") for t in tools]
    if len(tools) == 1:
        t = tools[0]
        name = names[0]
        args = t.get("input") or t.get("args") or {}
        if isinstance(args, dict):
            path_val = args.get("path") or args.get("file_path") or args.get("notebook_path")
            if path_val:
                base = pathlib.Path(str(path_val)).name
                verb = {"read_file": "Read", "write_file": "Wrote", "edit_file": "Edited", "notebook_edit": "Edited"}.get(name, name)
                return f"{verb} {base}"[:48]
            if name == "grep_text" and args.get("pattern"):
                return f"Searched `{str(args['pattern'])[:22]}`"
            if name == "glob_files" and args.get("pattern"):
                return f"Matched `{str(args['pattern'])[:22]}`"
            if name == "run_shell" and args.get("command"):
                return f"Ran `{str(args['command']).strip().splitlines()[0][:28]}`"
        return f"Ran {name}"

    reads = sum(1 for n in names if n in ("read_file", "read_files", "code_outline"))
    edits = sum(1 for n in names if n in ("edit_file", "multi_edit", "write_file", "apply_patch"))
    searches = sum(1 for n in names if n in ("grep_text", "glob_files", "web_search"))
    shells = sum(1 for n in names if n == "run_shell")
    parts: list[str] = []
    if reads:
        parts.append(f"Read {reads} file{'s' if reads != 1 else ''}")
    if searches:
        parts.append(f"Ran {searches} search{'es' if searches != 1 else ''}")
    if edits:
        parts.append(f"Edited {edits} file{'s' if edits != 1 else ''}")
    if shells:
        parts.append(f"Ran {shells} command{'s' if shells != 1 else ''}")
    if parts:
        return ", ".join(parts)[:60]
    return f"Completed {len(tools)} tool calls"


async def generate_tool_use_summary(
    tools: list[dict[str, Any]],
    *,
    provider: Any = None,
    last_assistant_text: str = "",
) -> str | None:
    """Generate a crisp past-tense summary label for a completed tool batch."""
    if not tools:
        return None
    if provider is None:
        return _deterministic_tool_summary(tools)
    try:
        items = []
        for t in tools[:10]:
            items.append(
                f"Tool: {t.get('name')}\nInput: {str(t.get('input', ''))[:240]}\nOutput: {str(t.get('output', ''))[:240]}"
            )
        prefix = f"User's intent: {last_assistant_text[:180]}\n\n" if last_assistant_text else ""
        msgs = [
            Message(role=Role.SYSTEM, content=TOOL_USE_SUMMARY_SYSTEM_PROMPT),
            Message(role=Role.USER, content=f"{prefix}Tools completed:\n\n" + "\n\n".join(items) + "\n\nLabel:"),
        ]
        chunks: list[str] = []
        async for ch in provider.stream(msgs, tools=None):
            if getattr(ch, "delta", None):
                chunks.append(str(ch.delta))
        label = "".join(chunks).strip().splitlines()[0].strip("-• ") if chunks else ""
        return label[:60] if label else _deterministic_tool_summary(tools)
    except Exception:
        return _deterministic_tool_summary(tools)


async def generate_agent_progress_summary(
    messages: list[Message],
    *,
    provider: Any = None,
    previous_summary: str | None = None,
) -> str | None:
    """Generate a 3-5 word present-tense (-ing) live progress label for a running subagent."""
    if len(messages) < 2:
        return None
    # Fast deterministic fallback from latest tool call
    last_tc = None
    for m in reversed(messages):
        if m.tool_calls:
            last_tc = m.tool_calls[-1]
            break
    fallback = None
    if last_tc is not None:
        p = str(last_tc.arguments.get("path") or last_tc.arguments.get("command") or "")
        base = pathlib.Path(p).name if p and "/" in p or "\\" in p else p[:24]
        verb = {
            "read_file": "Reading",
            "edit_file": "Editing",
            "write_file": "Writing",
            "grep_text": "Searching",
            "glob_files": "Scanning",
            "run_shell": "Running",
        }.get(last_tc.name, f"Calling {last_tc.name}")
        fallback = f"{verb} {base}".strip()[:48]

    if provider is None:
        return fallback
    try:
        prev_line = f'\nPrevious: "{previous_summary}" — say something NEW.\n' if previous_summary else ""
        prompt = (
            "Describe your most recent action in 3-5 words using present tense (-ing). "
            f"Name the file or function, not the branch. Do not use tools.{prev_line}"
        )
        chunks: list[str] = []
        async for ch in provider.stream([*messages[-8:], Message(role=Role.USER, content=prompt)], tools=None):
            if getattr(ch, "delta", None):
                chunks.append(str(ch.delta))
        out = "".join(chunks).strip().splitlines()[0].strip('"\' ') if chunks else ""
        return out[:60] if out else fallback
    except Exception:
        return fallback
