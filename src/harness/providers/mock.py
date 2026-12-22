# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/providers/mock.py - Deterministic MockProvider for unit tests and offline demos.

"""Deterministic MockProvider for unit tests and offline demos."""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from typing import Any

from ..core.types import Message, Usage
from .base import ModelChunk, ModelResponse


class MockProvider:
    """Queues scripted ModelResponses or invokes a deterministic responder callable."""

    def __init__(
        self,
        responses: list[ModelResponse] | None = None,
        responder: Callable[[list[Message], list[dict[str, Any]] | None], ModelResponse] | None = None,
        *,
        chunk_size: int = 12,
    ) -> None:
        self._responses = list(responses or [])
        self._responder = responder
        self._chunk_size = max(1, chunk_size)
        self.calls: list[list[Message]] = []

    def _next(self, messages: list[Message], tools: list[dict[str, Any]] | None) -> ModelResponse:
        self.calls.append(list(messages))
        if self._responder is not None:
            return self._responder(messages, tools)
        if self._responses:
            return self._responses.pop(0)
        return ModelResponse(content="ok", usage=Usage(input_tokens=4, output_tokens=2))

    async def complete(
        self,
        messages: list[Message],
        *,
        tools: list[dict[str, Any]] | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> ModelResponse:
        return self._next(messages, tools)

    async def stream(
        self,
        messages: list[Message],
        *,
        tools: list[dict[str, Any]] | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> AsyncIterator[ModelChunk]:
        resp = self._next(messages, tools)
        if resp.thinking:
            yield ModelChunk(thinking=resp.thinking)
        text = resp.content
        for i in range(0, len(text), self._chunk_size):
            yield ModelChunk(delta=text[i : i + self._chunk_size])
        yield ModelChunk(
            tool_calls=list(resp.tool_calls),
            usage=resp.usage,
            finish_reason=resp.finish_reason,
        )
