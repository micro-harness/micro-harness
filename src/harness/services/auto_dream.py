# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/services/auto_dream.py - 4-phase reflective memory consolidation (Dream) with lockfile guard.

"""4-phase reflective memory consolidation (`autoDream`) for grounded `MEMORY.md`."""

from __future__ import annotations

import os
import pathlib
import time
from typing import Any

ENTRYPOINT_NAME = "MEMORY.md"
MAX_ENTRYPOINT_LINES = 200
DEFAULT_LOCK_TTL_SECONDS = 3600


def build_consolidation_prompt(
    memory_root: str,
    transcript_dir: str,
    extra: str = "",
) -> str:
    """Build the 4-phase memory consolidation prompt (Orient -> Gather -> Consolidate -> Prune & Index)."""
    extra_block = f"\n\n## Additional context\n\n{extra}" if extra else ""
    return f"""\
# Dream: Memory Consolidation

You are performing a dream — a reflective pass over your memory files. Synthesize what you've learned recently into durable, well-organized memories so that future sessions can orient quickly.

Memory directory: `{memory_root}`
This directory already exists — read and write files directly with your file tools.

Session transcripts: `{transcript_dir}` (large files — grep narrowly, don't read whole files)

---

## Phase 1 — Orient

- List the memory directory to see what already exists
- Read `{ENTRYPOINT_NAME}` to understand the current index
- Skim existing topic files so you improve them rather than creating duplicates
- If `logs/` or `sessions/` subdirectories exist, review recent entries there

## Phase 2 — Gather recent signal

Look for new information worth persisting. Sources in rough priority order:

1. **Session memory & logs** if present — recent distilled work state
2. **Existing memories that drifted** — facts that contradict something you see in the codebase now
3. **Transcript search** — if you need specific context, grep transcripts narrowly for exact terms rather than reading whole files

Don't exhaustively read transcripts. Look only for things you already suspect matter.

## Phase 3 — Consolidate

For each thing worth remembering, write or update a memory file at the top level of the memory directory. Use the memory file format and type conventions from your system prompt's memory section (`user`, `feedback`, `project`, `reference`).

Focus on:
- Merging new signal into existing topic files rather than creating near-duplicates
- Converting relative dates ("yesterday", "last week") to absolute dates so they remain interpretable after time passes
- Deleting contradicted facts — if today's investigation disproves an old memory, fix it at the source

## Phase 4 — Prune and index

Update `{ENTRYPOINT_NAME}` so it stays under {MAX_ENTRYPOINT_LINES} lines AND under ~25KB. It's an **index**, not a dump — each entry should be one line under ~150 characters: `- [Title](file.md) — one-line hook`. Never write memory content directly into it.

- Remove pointers to memories that are now stale, wrong, or superseded
- Demote verbose entries: if an index line is over ~200 chars, shorten the line and move the detail to the topic file
- Add pointers to newly important memories
- Resolve contradictions — if two files disagree, fix the wrong one

---

Return a brief summary of what you consolidated, updated, or pruned. If nothing changed (memories are already tight), say so.{extra_block}"""


class ConsolidationLock:
    """File-based lock preventing concurrent memory consolidation runs."""

    def __init__(self, memory_root: pathlib.Path, ttl_seconds: int = DEFAULT_LOCK_TTL_SECONDS) -> None:
        self.lock_path = memory_root / ".dream.lock"
        self.ttl_seconds = ttl_seconds

    def acquire(self) -> bool:
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        if self.lock_path.exists():
            try:
                age = time.time() - self.lock_path.stat().st_mtime
                if age < self.ttl_seconds:
                    return False
                self.lock_path.unlink(missing_ok=True)
            except OSError:
                return False
        try:
            fd = os.open(str(self.lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(f"{os.getpid()}:{time.time():.3f}\n")
            return True
        except FileExistsError:
            return False
        except OSError:
            return False

    def release(self) -> None:
        try:
            self.lock_path.unlink(missing_ok=True)
        except OSError:
            pass


async def run_auto_dream(
    runtime: Any,
    *,
    session_id: str,
    agent: Any,
    extra: str = "",
) -> dict[str, Any]:
    """Run a locked 4-phase memory consolidation pass via the runtime."""
    from ..core.paths import project_data_dir

    storage_dir = getattr(runtime, "_storage_path", None) or project_data_dir()
    memory_root = pathlib.Path(storage_dir) / "memory"
    memory_root.mkdir(parents=True, exist_ok=True)
    lock = ConsolidationLock(memory_root)
    if not lock.acquire():
        return {"ok": False, "skipped": True, "reason": "consolidation_lock_active"}
    try:
        prompt = build_consolidation_prompt(str(memory_root), str(storage_dir), extra=extra)
        dream_agent = agent.with_instructions(agent.instructions)
        res = await runtime.run(dream_agent, prompt, session_id=f"{session_id}__dream")
        return {"ok": True, "summary": res.output}
    finally:
        lock.release()
