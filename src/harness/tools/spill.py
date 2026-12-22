# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/tools/spill.py - Oversized tool output spill store (adapted from deepseek-harness packages/spill).

"""Oversized tool output spill store (adapted from deepseek-harness packages/spill).

Keeps L0 working memory O(W) bounded by offloading large outputs to disk and
returning a compact head/tail preview + `spill://` reference pointer.
"""

from __future__ import annotations

import hashlib
import pathlib
import tempfile


class SpillStore:
    """Stores oversized tool outputs on disk with bounded in-RAM preview."""

    __slots__ = ("_dir", "_threshold", "_preview_chars", "_memory_fallback")

    def __init__(
        self,
        *,
        base_dir: pathlib.Path | None = None,
        threshold_bytes: int = 16_384,
        preview_chars: int = 1_024,
    ) -> None:
        self._threshold = threshold_bytes
        self._preview_chars = preview_chars
        self._dir = pathlib.Path(base_dir) if base_dir else None
        self._memory_fallback: dict[str, str] = {}

    def maybe_spill(self, content: str, *, label: str = "tool") -> tuple[str, str | None, bool]:
        """Return `(display_content, spill_ref, truncated)`."""
        encoded = content.encode("utf-8", errors="replace")
        if len(encoded) <= self._threshold:
            return content, None, False

        digest = hashlib.sha256(encoded).hexdigest()[:16]
        key = f"{label}_{digest}.txt"
        if self._dir is None:
            self._dir = pathlib.Path(tempfile.gettempdir()) / "harness_spill"
        try:
            self._dir.mkdir(parents=True, exist_ok=True)
            path = self._dir / key
            if not path.exists():
                path.write_text(content, encoding="utf-8")
            ref = f"spill://{path.as_posix()}"
        except OSError:
            self._memory_fallback[key] = content
            ref = f"spill://mem/{key}"

        half = max(128, self._preview_chars // 2)
        preview = (
            f"{content[:half]}\n\n"
            f"... [truncated {len(encoded)} bytes; full output at {ref}] ...\n\n"
            f"{content[-half:]}"
        )
        return preview, ref, True

    def read(self, ref: str) -> str | None:
        if ref.startswith("spill://mem/"):
            return self._memory_fallback.get(ref[len("spill://mem/") :])
        if ref.startswith("spill://"):
            path = pathlib.Path(ref[len("spill://") :])
            if path.is_file():
                return path.read_text(encoding="utf-8")
        return None
