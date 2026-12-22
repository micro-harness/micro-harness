# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/core/plugins.py - Effect-based plugin registry and async waterfall hook chain.

"""Effect-based plugin registry and async waterfall hook chain.

Inspired by deepseek-harness (Cordis): every registration returns a Disposer
callable so plugins mount and unmount cleanly in O(1) amortized time.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Awaitable, Callable
from typing import Any

Disposer = Callable[[], None]
NextFn = Callable[[Any], Awaitable[Any]]
WaterfallHook = Callable[[Any, NextFn], Awaitable[Any]]
ObserverHook = Callable[[Any], Awaitable[None] | None]


class PluginHost:
    """Lightweight container for reversible registrations and waterfall hooks."""

    __slots__ = ("_waterfalls", "_observers", "_disposers")

    def __init__(self) -> None:
        self._waterfalls: dict[str, list[tuple[int, WaterfallHook]]] = defaultdict(list)
        self._observers: dict[str, list[ObserverHook]] = defaultdict(list)
        self._disposers: list[Disposer] = []

    def effect(self, disposer: Disposer) -> Disposer:
        """Track a disposer callback for bulk teardown on runtime close."""
        self._disposers.append(disposer)

        def _dispose() -> None:
            try:
                self._disposers.remove(disposer)
            except ValueError:
                pass
            disposer()

        return _dispose

    def hook(
        self,
        name: str,
        fn: WaterfallHook,
        *,
        priority: int = 0,
    ) -> Disposer:
        """Register a waterfall middleware hook; listeners must call `await next(payload)`."""
        entry = (priority, fn)
        bucket = self._waterfalls[name]
        bucket.append(entry)
        bucket.sort(key=lambda item: item[0], reverse=True)

        def _dispose() -> None:
            try:
                bucket.remove(entry)
            except ValueError:
                pass

        return _dispose

    def on(self, name: str, fn: ObserverHook) -> Disposer:
        """Register a lightweight observer callback for a named event."""
        bucket = self._observers[name]
        bucket.append(fn)

        def _dispose() -> None:
            try:
                bucket.remove(fn)
            except ValueError:
                pass

        return _dispose

    async def run_waterfall(
        self,
        name: str,
        payload: Any,
        terminal: Callable[[Any], Awaitable[Any]],
    ) -> Any:
        """Execute waterfall hooks around `terminal(payload)` in priority order."""
        chain = self._waterfalls.get(name)
        if not chain:
            return await terminal(payload)

        hooks = [h for _, h in chain]

        async def _dispatch(idx: int, current: Any) -> Any:
            if idx >= len(hooks):
                return await terminal(current)
            hook_fn = hooks[idx]
            return await hook_fn(current, lambda nxt: _dispatch(idx + 1, nxt))

        return await _dispatch(0, payload)

    async def notify(self, name: str, payload: Any) -> None:
        """Invoke all observers for `name` sequentially."""
        import inspect

        bucket = self._observers.get(name)
        if not bucket:
            return
        for fn in tuple(bucket):
            res = fn(payload)
            if inspect.isawaitable(res):
                await res

    def dispose_all(self) -> None:
        """Run tracked disposers in LIFO order and clear registries."""
        while self._disposers:
            fn = self._disposers.pop()
            fn()
        self._waterfalls.clear()
        self._observers.clear()
