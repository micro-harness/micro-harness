# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/services/magic_docs.py - Living Markdown documentation auto-updater (# MAGIC DOC:).

"""MagicDocs automatically tracks and updates Markdown files starting with `# MAGIC DOC: <title>`."""

from __future__ import annotations

from dataclasses import dataclass
import pathlib
import re
from typing import Any

from ..core.types import Message, Role

_MAGIC_HEADER_RE = re.compile(r"^#\s*MAGIC\s+DOC:\s*(.+)$", re.IGNORECASE | re.MULTILINE)
_ITALICS_RE = re.compile(r"^[_*](.+?)[_*]\s*$")


@dataclass(frozen=True, slots=True)
class MagicDocHeader:
    title: str
    instructions: str = ""


def detect_magic_doc_header(content: str) -> MagicDocHeader | None:
    """Detect `# MAGIC DOC: <title>` and optional italicized instructions on the following line."""
    m = _MAGIC_HEADER_RE.search(content or "")
    if not m or not m.group(1):
        return None
    title = m.group(1).strip()
    after = content[m.end() :]
    next_m = re.match(r"^\s*\n(?:\s*\n)?(.+?)(?:\n|$)", after)
    if next_m and next_m.group(1):
        im = _ITALICS_RE.match(next_m.group(1).strip())
        if im and im.group(1):
            return MagicDocHeader(title=title, instructions=im.group(1).strip())
    return MagicDocHeader(title=title)


def build_magic_doc_update_prompt(
    doc_path: str,
    header: MagicDocHeader,
    current_content: str,
    recent_messages: list[Message],
) -> str:
    """Build a focused update prompt preserving the `# MAGIC DOC:` header."""
    excerpt = "\n".join(
        f"[{m.role.value.upper()}] {(m.content or '')[:800]}"
        for m in recent_messages[-12:]
        if m.role in (Role.USER, Role.ASSISTANT) and (m.content or "").strip()
    )
    extra = f"\nCustom instructions from document header: {header.instructions}\n" if header.instructions else ""
    return (
        f"You are updating a living Magic Doc at `{doc_path}` titled \"{header.title}\".{extra}\n"
        "Preserve the `# MAGIC DOC:` first line and any italicized instruction line verbatim.\n"
        "Update only sections affected by concrete findings from the recent conversation below. "
        "If nothing relevant changed, respond with `NO_CHANGES`.\n\n"
        f"<current_doc>\n{current_content[:8000]}\n</current_doc>\n\n"
        f"<recent_conversation>\n{excerpt}\n</recent_conversation>\n\n"
        "Return either `NO_CHANGES` or the complete updated markdown document:"
    )


class MagicDocsRegistry:
    """Tracks Magic Doc file paths discovered during a session and updates them on demand or after turns."""

    def __init__(self) -> None:
        self._tracked: dict[str, MagicDocHeader] = {}

    def register_if_magic(self, file_path: str | pathlib.Path, content: str) -> MagicDocHeader | None:
        header = detect_magic_doc_header(content)
        if header is not None:
            self._tracked[str(pathlib.Path(file_path).resolve())] = header
        return header

    def list_tracked(self) -> list[dict[str, str]]:
        return [{"path": p, "title": h.title, "instructions": h.instructions} for p, h in self._tracked.items()]

    def clear(self) -> None:
        self._tracked.clear()

    async def update_all(self, provider: Any, recent_messages: list[Message]) -> list[str]:
        """Re-read tracked Magic Docs and update any whose content is affected by `recent_messages`."""
        updated_paths: list[str] = []
        for raw_path in list(self._tracked.keys()):
            fpath = pathlib.Path(raw_path)
            if not fpath.is_file():
                self._tracked.pop(raw_path, None)
                continue
            current = fpath.read_text(encoding="utf-8", errors="replace")
            header = detect_magic_doc_header(current)
            if header is None:
                self._tracked.pop(raw_path, None)
                continue
            self._tracked[raw_path] = header
            prompt = build_magic_doc_update_prompt(raw_path, header, current, recent_messages)
            chunks: list[str] = []
            try:
                async for ch in provider.stream([Message(role=Role.USER, content=prompt)], tools=None):
                    if getattr(ch, "delta", None):
                        chunks.append(str(ch.delta))
            except Exception:
                continue
            result = "".join(chunks).strip()
            if not result or result == "NO_CHANGES" or not detect_magic_doc_header(result):
                continue
            fpath.write_text(result + "\n", encoding="utf-8")
            updated_paths.append(raw_path)
        return updated_paths
