# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/core/events.py - Async EventBus separating durable session events from transient stream frames.

"""Async EventBus separating durable session events from transient stream frames."""

from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import AsyncIterator, Callable
import inspect
from typing import Any

from .types import StreamEvent

Subscriber = Callable[[StreamEvent], Any]


class EventBus:
    """In-process async event bus with monotonic sequence IDs and bounded replay."""

    __slots__ = ("_seq", "_subscribers", "_history", "_max_history", "_durable_sink")

    def __init__(
        self,
        *,
        max_history: int = 1024,
        durable_sink: Callable[[StreamEvent], Any] | None = None,
    ) -> None:
        self._seq = 0
        self._subscribers: list[Subscriber] = []
        self._history: deque[StreamEvent] = deque(maxlen=max_history)
        self._max_history = max_history
        self._durable_sink = durable_sink

    @property
    def last_seq(self) -> int:
        return self._seq

    def set_durable_sink(self, sink: Callable[[StreamEvent], Any] | None) -> None:
        self._durable_sink = sink

    def subscribe(self, fn: Subscriber) -> Callable[[], None]:
        self._subscribers.append(fn)

        def _unsub() -> None:
            try:
                self._subscribers.remove(fn)
            except ValueError:
                pass

        return _unsub

    def replay_since(self, last_event_id: int, *, session_id: str | None = None) -> list[StreamEvent]:
        events = list(self._history) if last_event_id <= 0 else [ev for ev in self._history if ev.seq > last_event_id]
        if session_id is not None:
            return [ev for ev in events if ev.session_id == session_id]
        return events

    async def emit(self, event: StreamEvent) -> StreamEvent:
        self._seq += 1
        event.seq = self._seq
        self._history.append(event)

        if event.durable and self._durable_sink is not None:
            res = self._durable_sink(event)
            if inspect.isawaitable(res):
                await res

        for sub in tuple(self._subscribers):
            res = sub(event)
            if inspect.isawaitable(res):
                await res
        return event

    async def stream_events(
        self,
        *,
        run_id: str | None = None,
        last_event_id: int = 0,
        queue_size: int = 256,
    ) -> AsyncIterator[StreamEvent]:
        """Yield events matching `run_id` with bounded per-subscriber buffering."""
        queue: asyncio.Queue[StreamEvent] = asyncio.Queue(maxsize=queue_size)

        def _push(ev: StreamEvent) -> None:
            if run_id is not None and ev.run_id != run_id:
                return
            if queue.full():
                # Never stall the agent loop for a slow UI/TUI consumer:
                # drop oldest transient delta if possible, otherwise oldest frame.
                try:
                    queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            try:
                queue.put_nowait(ev)
            except asyncio.QueueFull:
                pass

        unsub = self.subscribe(_push)
        try:
            for ev in self.replay_since(last_event_id):
                if run_id is None or ev.run_id == run_id:
                    yield ev
            while True:
                ev = await queue.get()
                yield ev
        finally:
            unsub()
