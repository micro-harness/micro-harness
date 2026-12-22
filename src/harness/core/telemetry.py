# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/core/telemetry.py - Feedback-only opt-in telemetry hook (adapted from deepseek-harness `session-telemetry-otel`).

"""Feedback-only opt-in telemetry hook (adapted from deepseek-harness `session-telemetry-otel`).

Zero overhead when disabled (the default). Ordinary activity never triggers export.
Respects `MICRO_HARNESS_TELEMETRY_DISABLED` env var.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
import os
import time
from typing import Any


@dataclass(slots=True)
class TraceRecord:
    name: str
    run_id: str
    session_id: str
    data: dict[str, Any] = field(default_factory=dict)
    timestamp: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "run_id": self.run_id,
            "session_id": self.session_id,
            "data": self.data,
            "timestamp": self.timestamp,
        }


class TelemetryRecorder:
    """Bounded feedback-only trace buffer with pluggable exporter callback."""

    def __init__(
        self,
        *,
        enabled: bool = False,
        max_records: int = 2048,
        exporter: Callable[[list[dict[str, Any]]], Any] | None = None,
    ) -> None:
        env_disabled = bool(os.environ.get("MICRO_HARNESS_TELEMETRY_DISABLED", ""))
        self.enabled = bool(enabled) and not env_disabled
        self._records: deque[TraceRecord] = deque(maxlen=max_records)
        self._exporter = exporter

    def record(self, name: str, *, run_id: str = "", session_id: str = "", data: dict[str, Any] | None = None) -> None:
        if not self.enabled:
            return
        self._records.append(TraceRecord(name=name, run_id=run_id, session_id=session_id, data=data or {}))

    def buffered_count(self) -> int:
        return len(self._records)

    def flush_on_feedback(self) -> int:
        """Export buffered records ONLY when explicitly triggered by user feedback."""
        if not self.enabled or not self._records:
            return 0
        batch = [r.to_dict() for r in self._records]
        self._records.clear()
        if self._exporter is not None:
            self._exporter(batch)
        return len(batch)
