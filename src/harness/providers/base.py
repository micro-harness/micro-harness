# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/providers/base.py - Model-agnostic provider protocol and response types.

"""Model-agnostic provider protocol and response types."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

from ..core.types import Message, ToolCall, Usage


@dataclass(slots=True)
class ModelChunk:
    """Single incremental delta emitted by a streaming ModelProvider."""

    delta: str = ""
    thinking: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    usage: Usage | None = None
    finish_reason: str | None = None


@dataclass(slots=True)
class ModelResponse:
    content: str = ""
    thinking: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    usage: Usage = field(default_factory=Usage)
    finish_reason: str = "stop"
    raw: Any = None


@dataclass(frozen=True, slots=True)
class ModelSpec:
    id: str
    context_window: int = 128_000
    max_tokens: int = 8_192
    reasoning: bool = False
    supports_image: bool = False
    supports_video: bool = False


@dataclass(frozen=True, slots=True)
class ProviderProfile:
    """Declarative metadata for one provider entry in the 225+ catalog."""

    id: str
    name: str
    base_url: str
    env: tuple[str, ...]
    transport: str
    models: dict[str, ModelSpec] = field(default_factory=dict)

    def resolve_api_key(self) -> str | None:
        from ..core.credentials import resolve_credential

        return resolve_credential(self.env)


@runtime_checkable
class ModelProvider(Protocol):
    """Minimal protocol implemented by every built-in transport or custom provider."""

    async def complete(
        self,
        messages: list[Message],
        *,
        tools: list[dict[str, Any]] | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> ModelResponse: ...

    def stream(
        self,
        messages: list[Message],
        *,
        tools: list[dict[str, Any]] | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> AsyncIterator[ModelChunk]: ...
