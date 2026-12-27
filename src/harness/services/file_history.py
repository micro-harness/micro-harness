# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/services/file_history.py - Per-turn file snapshots for /undo and /revert restoration.

"""Per-turn file snapshots so `/undo` and `/revert` restore modified files on disk."""

from __future__ import annotations

import pathlib
from typing import Any

from ..extensibility.hooks import HookDecision
from ..core.types import ToolCall


class FileHistoryStore:
    """Stores pre-modification file contents keyed by (session_id, turn_index, path)."""

    def __init__(self) -> None:
        # session_id -> list of (turn_index, path_str, original_bytes | None)
        self._records: dict[str, list[tuple[int, str, bytes | None]]] = {}
        self._turn_seen: dict[tuple[str, int, str], bool] = {}

    def snapshot(self, session_id: str, turn_index: int, path: str | pathlib.Path) -> None:
        try:
            fpath = pathlib.Path(path).resolve()
        except OSError:
            return
        key = (session_id, turn_index, str(fpath))
        if key in self._turn_seen:
            return
        self._turn_seen[key] = True
        orig: bytes | None = None
        if fpath.is_file():
            try:
                orig = fpath.read_bytes()
            except OSError:
                return
        self._records.setdefault(session_id, []).append((turn_index, str(fpath), orig))

    def restore_from_turn(self, session_id: str, user_turn_index: int) -> list[str]:
        """Restore all files modified in `turn >= user_turn_index` in reverse order."""
        entries = self._records.get(session_id, [])
        if not entries:
            return []
        keep: list[tuple[int, str, bytes | None]] = []
        revert: list[tuple[int, str, bytes | None]] = []
        for item in entries:
            if item[0] >= user_turn_index:
                revert.append(item)
            else:
                keep.append(item)
        self._records[session_id] = keep
        for t_idx, p_str, _ in revert:
            self._turn_seen.pop((session_id, t_idx, p_str), None)

        restored: list[str] = []
        seen_paths: set[str] = set()
        # Apply oldest snapshot per path among reverted turns
        for _t_idx, p_str, orig in revert:
            if p_str in seen_paths:
                continue
            seen_paths.add(p_str)
            fpath = pathlib.Path(p_str)
            try:
                if orig is None:
                    if fpath.is_file():
                        fpath.unlink()
                        restored.append(p_str)
                else:
                    fpath.parent.mkdir(parents=True, exist_ok=True)
                    fpath.write_bytes(orig)
                    restored.append(p_str)
            except OSError:
                pass
        return restored

    def make_pre_hook(self, session_id: str, turn_index: int, workspace_root: pathlib.Path | None) -> Any:
        def _pre(call: ToolCall) -> HookDecision:
            if call.name in ("write_file", "edit_file", "apply_patch"):
                p = call.arguments.get("path")
                if isinstance(p, str) and p.strip():
                    cand = pathlib.Path(p)
                    if not cand.is_absolute() and workspace_root is not None:
                        cand = workspace_root / cand
                    self.snapshot(session_id, turn_index, cand)
            elif call.name == "multi_edit":
                edits = call.arguments.get("edits")
                if isinstance(edits, list):
                    for item in edits:
                        if isinstance(item, dict) and isinstance(item.get("path"), str):
                            cand = pathlib.Path(item["path"])
                            if not cand.is_absolute() and workspace_root is not None:
                                cand = workspace_root / cand
                            self.snapshot(session_id, turn_index, cand)
            return HookDecision(allow=True)

        return _pre
