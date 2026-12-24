# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/tools/memory_tools.py - Evan-style MEMORY.md tools (memory_read, memory_write, memory_search).

"""Cross-session persistent MEMORY.md recall and memory_read/write/search tools (ported from `evan` `experimental/auto-memory`)."""

from __future__ import annotations

import pathlib
from typing import Any

from .base import ToolSpec

MAX_INJECT_CHARS = 4000


def _read_if_exists(path: pathlib.Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _resolve_scope_path(
    scope: str,
    *,
    storage_dir: pathlib.Path,
    workspace_root: pathlib.Path | None,
) -> pathlib.Path:
    if (scope or "").strip().lower() == "workspace" and workspace_root is not None:
        return workspace_root.resolve() / ".mh" / "MEMORY.md"
    return storage_dir.resolve() / "memory" / "MEMORY.md"


def load_auto_memory_context(
    *,
    storage_dir: pathlib.Path | None,
    workspace_root: pathlib.Path | None,
) -> str:
    """Load curated global & workspace MEMORY.md notes (max 4000 chars each, `evan` pattern)."""
    global_path = (storage_dir.resolve() / "memory" / "MEMORY.md") if storage_dir is not None else None
    global_text = _read_if_exists(global_path).strip()[:MAX_INJECT_CHARS] if global_path is not None else ""
    ws_text = ""
    if workspace_root is not None:
        ws_path = workspace_root.resolve() / ".mh" / "MEMORY.md"
        ws_text = _read_if_exists(ws_path).strip()[:MAX_INJECT_CHARS]
    if not global_text and not ws_text:
        return ""
    parts = [
        f"### Global Memory ({global_path})\n{global_text}" if (global_text and global_path is not None) else "",
        f"### Workspace Memory\n{ws_text}" if ws_text else "",
    ]
    body = "\n\n".join(p for p in parts if p)
    return (
        "Persistent cross-session memory (use `memory_write` to record durable preferences, lessons, or facts):\n\n"
        f"{body}"
    )


def make_memory_tools(
    storage_dir: Any = None,
    *,
    workspace_root: pathlib.Path | None = None,
) -> tuple[ToolSpec, ...]:
    """Expose `memory_read`, `memory_write`, and `memory_search` (`evan` `auto-memory` 1:1 port)."""
    if storage_dir is None:
        base_storage = pathlib.Path(".micro_harness_data")
    elif hasattr(storage_dir, "db_path"):
        base_storage = pathlib.Path(storage_dir.db_path).parent
    else:
        base_storage = pathlib.Path(storage_dir)

    async def memory_read(scope: str = "global") -> str:
        """Read persistent cross-session MEMORY.md (global user memory or workspace memory)."""
        sc = "workspace" if (scope or "").strip().lower() == "workspace" else "global"
        path = _resolve_scope_path(sc, storage_dir=base_storage, workspace_root=workspace_root)
        content = _read_if_exists(path)
        return content if content.strip() else f"(empty memory at {path})"

    async def memory_write(content: str, scope: str = "global", mode: str = "append") -> str:
        """Append or replace content in persistent cross-session MEMORY.md."""
        sc = "workspace" if (scope or "").strip().lower() == "workspace" else "global"
        md = "replace" if (mode or "").strip().lower() == "replace" else "append"
        path = _resolve_scope_path(sc, storage_dir=base_storage, workspace_root=workspace_root)
        path.parent.mkdir(parents=True, exist_ok=True)
        if md == "replace":
            nxt = content
        else:
            existing = _read_if_exists(path).rstrip()
            nxt = (f"{existing}\n{content.lstrip()}\n" if existing else f"{content.lstrip()}\n")
        path.write_text(nxt, encoding="utf-8")
        return f"Saved memory to {path}"

    async def memory_search(query: str) -> str:
        """Search persistent global and workspace MEMORY.md files for matching lines."""
        q = str(query or "").lower().strip()
        if not q:
            return "No matching memory entries."
        paths = [_resolve_scope_path("global", storage_dir=base_storage, workspace_root=workspace_root)]
        if workspace_root is not None:
            paths.append(_resolve_scope_path("workspace", storage_dir=base_storage, workspace_root=workspace_root))
        hits: list[str] = []
        for path in paths:
            raw = _read_if_exists(path)
            if not raw:
                continue
            for idx, line in enumerate(raw.splitlines(), 1):
                if q in line.lower():
                    hits.append(f"{path}:{idx}: {line}")
        return "\n".join(hits[:40]) if hits else "No matching memory entries."

    return (
        ToolSpec(
            name="memory_read",
            fn=memory_read,
            description="Read persistent cross-session MEMORY.md (global user memory or workspace memory).",
            parameters={
                "type": "object",
                "properties": {
                    "scope": {"type": "string", "enum": ["global", "workspace"], "description": "Memory scope (default global)."},
                },
                "required": [],
            },
            access="read",
        ),
        ToolSpec(
            name="memory_write",
            fn=memory_write,
            description="Append or replace content in persistent cross-session MEMORY.md so facts, preferences, and lessons survive across sessions.",
            parameters={
                "type": "object",
                "properties": {
                    "scope": {"type": "string", "enum": ["global", "workspace"], "description": "Memory scope (default global)."},
                    "mode": {"type": "string", "enum": ["append", "replace"], "description": "Append a note or replace the full file (default append)."},
                    "content": {"type": "string", "description": "Markdown content to save."},
                },
                "required": ["content"],
            },
            access="write",
        ),
        ToolSpec(
            name="memory_search",
            fn=memory_search,
            description="Search persistent global and workspace MEMORY.md files for matching lines.",
            parameters={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Case-insensitive keyword to search for."},
                },
                "required": ["query"],
            },
            access="read",
        ),
    )
