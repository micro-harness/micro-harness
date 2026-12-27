# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/services/extract_memories.py - Automatic background memory extraction into MEMORY.md.

"""Background memory extraction (`MemoryExtractor`) keeping `MEMORY.md` fresh after turns."""

from __future__ import annotations

from dataclasses import dataclass
import json
import pathlib
import re
from typing import Any

from ..core.types import Message, Role, StreamEvent
from ..security.secret_scanner import scan_for_secrets

_VALID_TYPES = frozenset({"user", "feedback", "project", "reference"})


def _is_model_visible(msg: Message) -> bool:
    return msg.role in (Role.USER, Role.ASSISTANT)


def has_memory_writes_since(messages: list[Message], start_index: int) -> bool:
    """Return True if the main agent already wrote to memory since `start_index` (mutual exclusion)."""
    for msg in messages[max(0, start_index) :]:
        if msg.role != Role.ASSISTANT:
            continue
        for tc in msg.tool_calls or ():
            if tc.name == "memory_write":
                return True
            if tc.name in ("write_file", "edit_file"):
                p = str(tc.arguments.get("path", "")).replace("\\", "/").lower()
                if "/memory/" in p or p.endswith("memory.md"):
                    return True
    return False


def build_extract_memory_prompt(messages: list[Message], existing_manifest: str = "") -> str:
    """Build a compact JSON extraction prompt for durable non-task memories."""
    transcript_lines: list[str] = []
    for m in messages[-16:]:
        if not _is_model_visible(m):
            continue
        txt = (m.content or "").strip()
        if not txt:
            continue
        transcript_lines.append(f"[{m.role.value.upper()}] {txt[:1200]}")

    manifest_block = (
        f"\nExisting memory files (update instead of duplicating):\n{existing_manifest}\n"
        if existing_manifest.strip()
        else ""
    )
    return (
        "You are a background memory extractor. Analyze ONLY the recent conversation below and extract durable facts "
        "worth remembering in future sessions. Return a JSON array of objects (or `[]` if nothing durable emerged).\n\n"
        "Allowed types:\n"
        "- `user`: user's role, expertise, preferences, workflow style\n"
        "- `feedback`: explicit corrections or confirmed approaches on how to work\n"
        "- `project`: ongoing goals, constraints, or decisions not obvious from code/git\n"
        "- `reference`: pointers to external resources, URLs, dashboards, tickets\n\n"
        "DO NOT save: ephemeral tasks, code structure derivable from git/files, secrets/API keys/tokens, or speculation.\n"
        f"{manifest_block}\n"
        'Output ONLY valid JSON array: [{"slug": "kebab-case", "type": "user|feedback|project|reference", '
        '"title": "Short Title", "description": "One-line hook", "body": "Concise factual note"}]\n\n'
        "Recent conversation:\n"
        + "\n".join(transcript_lines)
    )


@dataclass(slots=True)
class ExtractionResult:
    skipped: bool = False
    reason: str = ""
    saved_files: list[str] = None  # type: ignore[assignment]
    blocked_secrets: list[str] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if self.saved_files is None:
            self.saved_files = []
        if self.blocked_secrets is None:
            self.blocked_secrets = []


class MemoryExtractor:
    """Tracks per-session extraction cursors and extracts durable memories into `MEMORY.md`."""

    def __init__(self, memory_dir: pathlib.Path, *, min_new_messages: int = 2) -> None:
        self.memory_dir = pathlib.Path(memory_dir)
        self.min_new_messages = max(1, min_new_messages)
        self._cursors: dict[str, int] = {}
        self._in_flight: set[str] = set()

    def _existing_manifest(self) -> str:
        idx = self.memory_dir / "MEMORY.md"
        if idx.is_file():
            return idx.read_text(encoding="utf-8", errors="replace")[:4000]
        return ""

    def _write_memory_item(self, item: dict[str, Any]) -> tuple[str | None, list[str]]:
        mtype = str(item.get("type", "")).strip().lower()
        if mtype not in _VALID_TYPES:
            return None, []
        slug = re.sub(r"[^a-z0-9_-]+", "-", str(item.get("slug", "")).strip().lower()).strip("-")
        title = str(item.get("title", "")).strip() or slug
        desc = str(item.get("description", "")).strip()
        body = str(item.get("body", "")).strip()
        if not slug or not body:
            return None, []

        combined = f"{title}\n{desc}\n{body}"
        secrets = scan_for_secrets(combined)
        if secrets:
            return None, [s.label for s in secrets]

        self.memory_dir.mkdir(parents=True, exist_ok=True)
        fname = f"{slug}.md"
        fpath = self.memory_dir / fname
        content = (
            f"---\nname: {slug}\ndescription: {desc or title}\ntype: {mtype}\n---\n\n"
            f"{body}\n"
        )
        fpath.write_text(content, encoding="utf-8")

        idx_path = self.memory_dir / "MEMORY.md"
        idx_text = idx_path.read_text(encoding="utf-8", errors="replace") if idx_path.is_file() else ""
        pointer = f"- [{title}]({fname}) — {(desc or body[:100]).replace(chr(10), ' ')[:140]}"
        lines = [ln for ln in idx_text.splitlines() if f"]({fname})" not in ln]
        lines.append(pointer)
        idx_path.write_text("\n".join(lines).strip() + "\n", encoding="utf-8")
        return fname, []

    async def extract_if_due(
        self,
        session_id: str,
        messages: list[Message],
        provider: Any,
        *,
        event_bus: Any = None,
    ) -> ExtractionResult:
        """Run one background extraction pass if enough new messages accumulated and main agent didn't write memory."""
        if session_id in self._in_flight:
            return ExtractionResult(skipped=True, reason="in_flight")

        cursor = self._cursors.get(session_id, 0)
        if cursor > len(messages):
            # Context compacted — reset cursor cleanly
            cursor = 0

        if has_memory_writes_since(messages, cursor):
            self._cursors[session_id] = len(messages)
            return ExtractionResult(skipped=True, reason="main_agent_wrote_memory")

        new_visible = [m for m in messages[cursor:] if _is_model_visible(m)]
        if len(new_visible) < self.min_new_messages:
            return ExtractionResult(skipped=True, reason="below_threshold")

        self._in_flight.add(session_id)
        try:
            prompt = build_extract_memory_prompt(new_visible, self._existing_manifest())
            chunks: list[str] = []
            async for ch in provider.stream([Message(role=Role.USER, content=prompt)], tools=None):
                if getattr(ch, "delta", None):
                    chunks.append(str(ch.delta))
            raw = "".join(chunks).strip()
            self._cursors[session_id] = len(messages)

            m = re.search(r"\[[\s\S]*\]", raw)
            if not m:
                return ExtractionResult(skipped=False, reason="no_items")
            try:
                items = json.loads(m.group(0))
            except Exception:
                return ExtractionResult(skipped=False, reason="invalid_json")
            if not isinstance(items, list):
                return ExtractionResult(skipped=False, reason="not_list")

            saved: list[str] = []
            blocked: list[str] = []
            for entry in items[:6]:
                if not isinstance(entry, dict):
                    continue
                fname, sec = self._write_memory_item(entry)
                if fname:
                    saved.append(fname)
                if sec:
                    blocked.extend(sec)

            if saved and event_bus is not None:
                await event_bus.emit(
                    StreamEvent(
                        type="memory.extracted",
                        run_id="extract_mem",
                        agent_id="memory",
                        session_id=session_id,
                        data={"saved_files": saved, "blocked_secrets": blocked},
                    )
                )
            return ExtractionResult(skipped=False, saved_files=saved, blocked_secrets=blocked)
        finally:
            self._in_flight.discard(session_id)
