# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/context/instructions.py - Workspace instruction loader.

"""Workspace instruction loader.

Features:
- Climbs from `workspace_root` to the nearest `.git` project root marker.
- Loads candidate files (`AGENTS.md`, `CLAUDE.md`, `AGENTS.local.md`, `CLAUDE.local.md`)
  in broad-to-specific order.
- Deduplicates files whose trimmed content matches an earlier candidate.
- Enforces `max_bytes` (default 65,536): omits broader files before truncating the most specific file.
- Emits durable `context.injection` event with `source: "agent-instructions"`.
"""

from __future__ import annotations

import pathlib
from typing import Any

from ..core.events import EventBus
from ..core.types import StreamEvent

DEFAULT_CANDIDATES = ("AGENTS.md", "CLAUDE.md")
DEFAULT_LOCAL_CANDIDATES = ("AGENTS.local.md", "CLAUDE.local.md")


def find_project_root(start: pathlib.Path, markers: tuple[str, ...] = (".git",)) -> pathlib.Path:
    cur = start.resolve()
    while True:
        for marker in markers:
            if (cur / marker).exists():
                return cur
        parent = cur.parent
        if parent == cur:
            return start.resolve()
        cur = parent


def _dir_chain(root: pathlib.Path, target: pathlib.Path) -> list[pathlib.Path]:
    root = root.resolve()
    target = target.resolve()
    if not target.is_relative_to(root):
        return [target]
    chain: list[pathlib.Path] = []
    cur = target
    while True:
        chain.append(cur)
        if cur == root:
            break
        cur = cur.parent
    chain.reverse()
    return chain


class AgentInstructionsPlugin:
    """Loads bounded AGENTS.md/CLAUDE.md instructions and emits `context.injection` events."""

    name = "agent-instructions"

    def __init__(
        self,
        *,
        max_bytes: int = 65_536,
        candidates: tuple[str, ...] = DEFAULT_CANDIDATES,
        local_candidates: tuple[str, ...] = DEFAULT_LOCAL_CANDIDATES,
    ) -> None:
        self.max_bytes = max(1, max_bytes)
        self.candidates = candidates
        self.local_candidates = local_candidates
        self._cache: dict[str, str] = {}

    def load(self, workspace_root: pathlib.Path) -> dict[str, Any] | None:
        root = find_project_root(workspace_root)
        dirs = _dir_chain(root, workspace_root)
        seen_content: set[str] = set()
        entries: list[tuple[str, str]] = []

        for d in dirs:
            candidates = [*(d / n for n in (*self.candidates, *self.local_candidates))]
            from ..core.paths import APP_DIR_NAME

            rules_dir = d / APP_DIR_NAME / "rules"
            if rules_dir.is_dir():
                candidates.extend(sorted(rules_dir.glob("*.md")))
            for path in candidates:
                if not path.is_file():
                    continue
                try:
                    raw = path.read_text(encoding="utf-8", errors="replace").strip()
                except OSError:
                    continue
                if not raw or raw in seen_content:
                    continue
                seen_content.add(raw)
                label = path.relative_to(root).as_posix() if path.is_relative_to(root) else str(path)
                entries.append((label, raw))

        if not entries:
            return None

        # Enforce max_bytes: omit broader (earlier) files first; truncate most specific only if needed.
        rendered: list[tuple[str, str]] = []
        total = 0
        for label, body in reversed(entries):
            section_text = f"### Instructions from: {label}\n{body}"
            size = len(section_text.encode("utf-8"))
            if total + size <= self.max_bytes:
                rendered.append((label, section_text))
                total += size
            elif not rendered:
                # Most specific file alone exceeds budget: truncate it
                allowed = max(64, self.max_bytes - len(f"### Instructions from: {label}\n".encode("utf-8")) - 24)
                clipped = body.encode("utf-8")[:allowed].decode("utf-8", errors="ignore")
                section_text = f"### Instructions from: {label}\n{clipped}\n... [truncated]"
                rendered.append((label, section_text))
                total = len(section_text.encode("utf-8"))
                break
            else:
                break

        rendered.reverse()
        text = "\n\n".join(sec for _, sec in rendered)
        return {
            "source": "agent-instructions",
            "form": "snapshot",
            "supersedes_earlier": True,
            "files": [lbl for lbl, _ in rendered],
            "sections": [{"name": "agent-instructions", "text": text}],
            "text": text,
            "framed_text": f"<system-reminder>\n{text}\n</system-reminder>",
            "bytes": total,
        }

    async def inject_and_emit(
        self,
        *,
        event_bus: EventBus,
        run_id: str,
        agent_id: str,
        session_id: str,
        workspace_root: pathlib.Path,
    ) -> dict[str, Any] | None:
        payload = self.load(workspace_root)
        if payload is None:
            return None
        cache_key = session_id
        if self._cache.get(cache_key) == payload["text"]:
            return payload
        self._cache[cache_key] = payload["text"]
        await event_bus.emit(
            StreamEvent(
                type="context.injection",
                run_id=run_id,
                agent_id=agent_id,
                session_id=session_id,
                data={
                    "source": payload["source"],
                    "form": payload["form"],
                    "supersedes_earlier": payload["supersedes_earlier"],
                    "files": payload["files"],
                    "bytes": payload["bytes"],
                    "sections": payload["sections"],
                },
                durable=True,
            )
        )
        return payload
