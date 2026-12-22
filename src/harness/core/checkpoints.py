# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/core/checkpoints.py - Throttled projection cache and atomic durability checkpoints (adapted from dsh-base).

"""Throttled projection cache and atomic durability checkpoints (adapted from dsh-base).

Matches dsh-base defaults:
- ProjectionCache flushes every `write_every_events = 200` OR `write_interval_seconds = 5.0`.
- CheckpointStore writes atomic JSON snapshots via temp-file replace.
"""

from __future__ import annotations

import json
import pathlib
import time
from typing import Any


class ProjectionCache:
    """Write-behind throttled cache for fast session listing projections."""

    def __init__(
        self,
        path: str | pathlib.Path,
        *,
        write_every_events: int = 200,
        write_interval_seconds: float = 5.0,
    ) -> None:
        self.path = pathlib.Path(path)
        self.write_every_events = max(1, write_every_events)
        self.write_interval_seconds = max(0.0, float(write_interval_seconds))
        self._entries: dict[str, dict[str, Any]] = {}
        self._dirty_events = 0
        self._last_flush = time.monotonic()
        self.flush_count = 0

    def update(self, session_id: str, projection: dict[str, Any], *, now: float | None = None) -> bool:
        self._entries[session_id] = dict(projection)
        self._dirty_events += 1
        cur = now if now is not None else time.monotonic()
        if (
            self._dirty_events >= self.write_every_events
            or (cur - self._last_flush) >= self.write_interval_seconds
        ):
            self.flush(now=cur)
            return True
        return False

    def flush(self, *, now: float | None = None) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(json.dumps(self._entries, separators=(",", ":")), encoding="utf-8")
        tmp.replace(self.path)
        self._dirty_events = 0
        self._last_flush = now if now is not None else time.monotonic()
        self.flush_count += 1

    def load(self) -> dict[str, dict[str, Any]]:
        if not self.path.is_file():
            return {}
        data = json.loads(self.path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            self._entries = data
        return dict(self._entries)


class CheckpointStore:
    """Atomic crash-safe checkpoint snapshots per run."""

    def __init__(self, base_dir: str | pathlib.Path) -> None:
        self.base_dir = pathlib.Path(base_dir)

    def _path(self, run_id: str) -> pathlib.Path:
        safe = "".join(c for c in run_id if c.isalnum() or c in ("_", "-"))
        return self.base_dir / f"{safe}.json"

    def save(self, run_id: str, state: dict[str, Any]) -> pathlib.Path:
        self.base_dir.mkdir(parents=True, exist_ok=True)
        target = self._path(run_id)
        tmp = target.with_suffix(".json.tmp")
        payload = {"run_id": run_id, "saved_at": time.time(), "state": state}
        tmp.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
        tmp.replace(target)
        return target

    def load(self, run_id: str) -> dict[str, Any] | None:
        target = self._path(run_id)
        if not target.is_file():
            return None
        return json.loads(target.read_text(encoding="utf-8"))

    def delete(self, run_id: str) -> bool:
        target = self._path(run_id)
        if target.is_file():
            target.unlink()
            return True
        return False
