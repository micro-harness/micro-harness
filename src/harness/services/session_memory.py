# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/services/session_memory.py - Rolling 10-section session memory with per-section token budgets.

"""Rolling structured SessionMemory for lossless compaction and session continuity."""

from __future__ import annotations

import inspect
import pathlib
import re
from typing import Any

from ..core.types import Message, Role

MAX_SECTION_LENGTH = 2000
MAX_TOTAL_SESSION_MEMORY_TOKENS = 12000

DEFAULT_SESSION_MEMORY_TEMPLATE = """\
# Session Title
_A short and distinctive 5-10 word descriptive title for the session. Super info dense, no filler_

# Current State
_What is actively being worked on right now? Pending tasks not yet completed. Immediate next steps._

# Task specification
_What did the user ask to build? Any design decisions or other explanatory context_

# Files and Functions
_What are the important files? In short, what do they contain and why are they relevant?_

# Workflow
_What bash commands are usually run and in what order? How to interpret their output if not obvious?_

# Errors & Corrections
_Errors encountered and how they were fixed. What did the user correct? What approaches failed and should not be tried again?_

# Codebase and System Documentation
_What are the important system components? How do they work/fit together?_

# Learnings
_What has worked well? What has not? What to avoid? Do not duplicate items from other sections_

# Key results
_If the user asked a specific output such as an answer to a question, a table, or other document, repeat the exact result here_

# Worklog
_Step by step, what was attempted, done? Very terse summary for each step_
"""


def rough_token_count(text: str) -> int:
    """Fast heuristic token estimator (~4 chars/token)."""
    return max(0, (len(text) + 3) // 4)


def analyze_section_sizes(content: str) -> dict[str, int]:
    """Return approximate token count per `# Section` in a session memory document."""
    sections: dict[str, int] = {}
    current_section = ""
    buf: list[str] = []
    for line in content.splitlines():
        if line.startswith("# "):
            if current_section and buf:
                sections[current_section] = rough_token_count("\n".join(buf).strip())
            current_section = line.strip()
            buf = []
        else:
            buf.append(line)
    if current_section and buf:
        sections[current_section] = rough_token_count("\n".join(buf).strip())
    return sections


def generate_section_reminders(section_sizes: dict[str, int], total_tokens: int) -> str:
    """Build budget condensation reminders when total or per-section limits are exceeded."""
    over_budget = total_tokens > MAX_TOTAL_SESSION_MEMORY_TOKENS
    oversized = [
        f'- "{sec}" is ~{toks} tokens (limit: {MAX_SECTION_LENGTH})'
        for sec, toks in sorted(section_sizes.items(), key=lambda kv: kv[1], reverse=True)
        if toks > MAX_SECTION_LENGTH
    ]
    if not oversized and not over_budget:
        return ""
    parts: list[str] = []
    if over_budget:
        parts.append(
            f"\n\nCRITICAL: The session memory file is currently ~{total_tokens} tokens, "
            f"which exceeds the maximum of {MAX_TOTAL_SESSION_MEMORY_TOKENS} tokens. "
            "You MUST condense the file to fit within this budget. Aggressively shorten oversized sections "
            "by removing less important details, merging related items, and summarizing older entries. "
            'Prioritize keeping "Current State" and "Errors & Corrections" accurate and detailed.'
        )
    if oversized:
        hdr = (
            "Oversized sections to condense"
            if over_budget
            else "IMPORTANT: The following sections exceed the per-section limit and MUST be condensed"
        )
        parts.append(f"\n\n{hdr}:\n" + "\n".join(oversized))
    return "".join(parts)


def is_session_memory_empty(content: str, template: str = DEFAULT_SESSION_MEMORY_TEMPLATE) -> bool:
    """Return True if the notes still match the blank template."""
    return content.strip() == "" or content.strip() == template.strip()


def _substitute_variables(template: str, variables: dict[str, str]) -> str:
    return re.sub(r"\{\{(\w+)\}\}", lambda m: variables.get(m.group(1), m.group(0)), template)


def build_session_memory_update_prompt(current_notes: str, notes_path: str) -> str:
    """Build the session memory extraction/update prompt with section budget reminders."""
    base = f"""\
IMPORTANT: This message and these instructions are NOT part of the actual user conversation. Do NOT include any references to "note-taking", "session notes extraction", or these update instructions in the notes content.

Based on the user conversation above (EXCLUDING this note-taking instruction message as well as system prompt or past session summaries), output the updated session notes markdown for {{{{notesPath}}}}.

Current contents:
<current_notes_content>
{{{{currentNotes}}}}
</current_notes_content>

CRITICAL RULES:
- Maintain the exact structure with all 10 section headers (lines starting with '#') and italic _section description_ lines intact.
- NEVER modify, delete, or add section headers or italic _section description_ lines.
- ONLY update the actual content below each italic description line.
- Skip updating a section if there are no substantial new insights; never add filler like "No info yet".
- Write DETAILED, INFO-DENSE content: file paths, function names, error messages, exact commands, technical details.
- For "Key results", include the complete exact output the user requested.
- Keep each section under ~{MAX_SECTION_LENGTH} tokens; condense older details while keeping "Current State" and "Errors & Corrections" accurate.
- Return ONLY the complete updated markdown document, no preamble or fences."""

    prompt = _substitute_variables(base, {"currentNotes": current_notes, "notesPath": notes_path})
    sizes = analyze_section_sizes(current_notes)
    total = rough_token_count(current_notes)
    return prompt + generate_section_reminders(sizes, total)


def session_memory_path(storage_dir: pathlib.Path | None, session_id: str) -> pathlib.Path:
    from ..core.paths import default_storage_dir

    base = (storage_dir or default_storage_dir()) / "session_memory"
    base.mkdir(parents=True, exist_ok=True)
    safe_id = re.sub(r"[^A-Za-z0-9_.-]+", "_", session_id)
    return base / f"{safe_id}.md"


def load_session_memory(storage_dir: pathlib.Path | None, session_id: str) -> str:
    """Read persisted session memory for a session, or return the blank template."""
    p = session_memory_path(storage_dir, session_id)
    if p.is_file():
        try:
            return p.read_text(encoding="utf-8")
        except OSError:
            pass
    return DEFAULT_SESSION_MEMORY_TEMPLATE


async def update_session_memory(
    model: Any,
    messages: list[Message],
    *,
    storage_dir: pathlib.Path | None,
    session_id: str,
) -> str | None:
    """Generate and persist updated rolling SessionMemory for a session."""
    if not messages:
        return None
    path = session_memory_path(storage_dir, session_id)
    current = load_session_memory(storage_dir, session_id)
    recent = [
        Message(role=m.role, content=(m.content or "")[:2000])
        for m in messages[-40:]
        if m.role in (Role.USER, Role.ASSISTANT) and (m.content or "").strip()
    ]
    if not recent:
        return None
    recent.append(Message(role=Role.USER, content=build_session_memory_update_prompt(current, str(path))))

    kwargs: dict[str, Any] = {"tools": None}
    try:
        params = inspect.signature(model.stream).parameters
        if "max_tokens" in params:
            kwargs["max_tokens"] = 4096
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
    updated = "".join(parts).strip()
    if not updated or "# Current State" not in updated:
        return None
    from ..security.secret_scanner import redact_secrets

    updated = redact_secrets(updated)
    path.write_text(updated + "\n", encoding="utf-8")
    return updated
