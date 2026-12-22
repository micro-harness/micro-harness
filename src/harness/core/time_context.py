# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/core/time_context.py - Opt-in request clock context plugin adapted from deepseek-harness/packages/context/time-context.

"""Opt-in request clock context plugin adapted from deepseek-harness/packages/context/time-context.

Features:
- Formats current ISO timestamp with numeric offset and IANA time zone.
- Resolves request-local client time zone (or configured/local fallback).
- Tracks elapsed time since the preceding model-visible message (step 1) or step context (step > 1).
- Minimum refresh interval scheduling (`refresh_interval_ms = 600_000` default; `0` = every step).
- Emits durable `context.injection` events with `form: "snapshot"` and `supersedes_earlier: true`.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import time
from typing import Any
from zoneinfo import ZoneInfo

from .events import EventBus
from .types import StreamEvent


def format_duration(elapsed_ms: float) -> str:
    """Format non-negative elapsed ms into compact whole-second units (`1d 2h 3m 4s`)."""
    total_sec = int(max(0.0, elapsed_ms) // 1000)
    days, rem = divmod(total_sec, 86_400)
    hours, rem = divmod(rem, 3_600)
    minutes, seconds = divmod(rem, 60)
    parts: list[str] = []
    if days > 0:
        parts.append(f"{days}d")
    if hours > 0:
        parts.append(f"{hours}h")
    if minutes > 0:
        parts.append(f"{minutes}m")
    parts.append(f"{seconds}s")
    return " ".join(parts)


def _resolve_tz(tz_name: str | None) -> tuple[Any, str]:
    if tz_name:
        return ZoneInfo(tz_name), tz_name
    local_tz = datetime.now().astimezone().tzinfo or timezone.utc
    key = getattr(local_tz, "key", None) or local_tz.tzname(None) or "UTC"
    return local_tz, str(key)


@dataclass(slots=True)
class _SessionClock:
    last_message_ms: float | None = None
    last_injection_ms: float | None = None
    last_turn_injection_ms: float | None = None
    turn_count: int = 0


class TimeContextPlugin:
    """Injects source-attributed `time-context` snapshots and emits `context.injection` events."""

    name = "time-context"

    def __init__(
        self,
        *,
        time_zone: str | None = None,
        refresh_interval_ms: int = 600_000,
    ) -> None:
        if not isinstance(refresh_interval_ms, int) or refresh_interval_ms < 0:
            raise ValueError(f"refresh_interval_ms must be a non-negative integer, got {refresh_interval_ms!r}")
        self._tz_info, self._tz_label = _resolve_tz(time_zone)
        self.refresh_interval_ms = refresh_interval_ms
        self._sessions: dict[str, _SessionClock] = {}

    def note_message(self, session_id: str, timestamp_ms: float | None = None) -> None:
        clock = self._sessions.setdefault(session_id, _SessionClock())
        clock.last_message_ms = timestamp_ms if timestamp_ms is not None else time.time() * 1000.0

    def sample(
        self,
        *,
        session_id: str,
        step: int,
        turn: int | None = None,
        client_time_zone: str | None = None,
        now_ms: float | None = None,
    ) -> dict[str, Any] | None:
        """Return a `context.injection` payload if due, else None."""
        clock = self._sessions.setdefault(session_id, _SessionClock())
        current_ms = now_ms if now_ms is not None else time.time() * 1000.0

        if (
            self.refresh_interval_ms > 0
            and clock.last_injection_ms is not None
            and (current_ms - clock.last_injection_ms) < self.refresh_interval_ms
        ):
            return None

        if step == 1:
            if turn is not None:
                clock.turn_count = turn
            else:
                clock.turn_count += 1
            previous_ms = clock.last_message_ms
            baseline = "model-visible message"
        else:
            previous_ms = clock.last_turn_injection_ms
            baseline = "step context"

        active_turn = turn if turn is not None else max(1, clock.turn_count)

        tz_info, tz_label = _resolve_tz(client_time_zone) if client_time_zone else (self._tz_info, self._tz_label)
        dt = datetime.fromtimestamp(current_ms / 1000.0, tz=tz_info)
        stamp = f"{dt.isoformat(timespec='seconds')}[{tz_label}]"
        elapsed = "unavailable" if previous_ms is None else format_duration(current_ms - previous_ms)

        text = (
            f"Time sampled while preparing turn {active_turn}, step {step}: {stamp}\n"
            f"Browser time zone for this request: {tz_label}. Interpret otherwise-unqualified dates and times in this zone.\n"
            f"Elapsed since the preceding {baseline}: {elapsed}."
        )

        clock.last_injection_ms = current_ms
        clock.last_turn_injection_ms = current_ms

        return {
            "source": "time-context",
            "form": "snapshot",
            "supersedes_earlier": True,
            "turn": active_turn,
            "step": step,
            "time_zone": tz_label,
            "timestamp": stamp,
            "elapsed": elapsed,
            "sections": [{"name": "time-context", "text": text}],
            "text": text,
            "framed_text": f"<system-reminder>\n{text}\n</system-reminder>",
        }

    async def inject_and_emit(
        self,
        *,
        event_bus: EventBus,
        run_id: str,
        agent_id: str,
        session_id: str,
        step: int,
        client_time_zone: str | None = None,
        now_ms: float | None = None,
    ) -> dict[str, Any] | None:
        payload = self.sample(
            session_id=session_id,
            step=step,
            client_time_zone=client_time_zone,
            now_ms=now_ms,
        )
        if payload is None:
            return None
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
                    "sections": payload["sections"],
                    "turn": payload["turn"],
                    "step": payload["step"],
                    "time_zone": payload["time_zone"],
                },
                durable=True,
            )
        )
        return payload
