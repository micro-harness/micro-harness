# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/core/types.py - Core kernel types using __slots__ dataclasses for minimal memory overhead.

"""Core kernel types using __slots__ dataclasses for minimal memory overhead."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
import time
from typing import Any
import uuid


def new_id(prefix: str = "") -> str:
    short = uuid.uuid4().hex[:12]
    return f"{prefix}_{short}" if prefix else short


class Role(StrEnum):
    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"
    TOOL = "tool"


class RunStatus(StrEnum):
    CREATED = "created"
    READY = "ready"
    RUNNING = "running"
    PAUSED = "paused"
    INTERRUPTED = "interrupted"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass(slots=True)
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "name": self.name, "arguments": self.arguments}


@dataclass(slots=True)
class ToolResult:
    call_id: str
    name: str
    content: str
    ok: bool = True
    error: str | None = None
    spill_ref: str | None = None
    truncated: bool = False
    images: list[str] = field(default_factory=list)
    videos: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "call_id": self.call_id,
            "name": self.name,
            "ok": self.ok,
            "content": self.content,
        }
        if self.error is not None:
            data["error"] = self.error
        if self.spill_ref is not None:
            data["spill_ref"] = self.spill_ref
        if self.truncated:
            data["truncated"] = True
        if self.images:
            data["image_count"] = len(self.images)
        if self.videos:
            data["video_count"] = len(self.videos)
        return data


@dataclass(slots=True)
class Message:
    role: Role
    content: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    tool_call_id: str | None = None
    name: str | None = None
    images: list[str] = field(default_factory=list)
    videos: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
    created_at: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {"role": str(self.role), "content": self.content}
        if self.tool_calls:
            d["tool_calls"] = [tc.to_dict() for tc in self.tool_calls]
        if self.tool_call_id is not None:
            d["tool_call_id"] = self.tool_call_id
        if self.name is not None:
            d["name"] = self.name
        if self.images:
            d["images"] = list(self.images)
        if self.videos:
            d["videos"] = list(self.videos)
        return d

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Message:
        raw_tcs = data.get("tool_calls")
        tcs = (
            [ToolCall(id=t["id"], name=t["name"], arguments=dict(t.get("arguments", {}))) for t in raw_tcs]
            if raw_tcs
            else []
        )
        raw_imgs = data.get("images")
        raw_vids = data.get("videos")
        raw_meta = data.get("metadata")
        return cls(
            role=Role(data["role"]),
            content=data.get("content", ""),
            tool_calls=tcs,
            tool_call_id=data.get("tool_call_id"),
            name=data.get("name"),
            images=list(raw_imgs) if raw_imgs else [],
            videos=list(raw_vids) if raw_vids else [],
            metadata=dict(raw_meta) if raw_meta else {},
            created_at=float(data.get("created_at", time.time())),
        )


@dataclass(slots=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cached_tokens: int = 0
    cost_usd: float = 0.0

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens

    def add(self, other: Usage) -> None:
        self.input_tokens += other.input_tokens
        self.output_tokens += other.output_tokens
        self.cached_tokens += other.cached_tokens
        self.cost_usd += other.cost_usd

    def to_dict(self) -> dict[str, Any]:
        return {
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "cached_tokens": self.cached_tokens,
            "total_tokens": self.total_tokens,
            "cost_usd": round(self.cost_usd, 6),
        }


@dataclass(slots=True)
class Budget:
    max_steps: int = 48
    max_tokens: int | None = 2_000_000
    max_cost_usd: float | None = None
    max_wall_seconds: float | None = None

    def check(self, *, steps: int, usage: Usage, elapsed: float) -> str | None:
        if steps >= self.max_steps:
            return f"max_steps exceeded ({steps} >= {self.max_steps})"
        if self.max_tokens is not None and usage.total_tokens >= self.max_tokens:
            return f"max_tokens exceeded ({usage.total_tokens} >= {self.max_tokens})"
        if self.max_cost_usd is not None and usage.cost_usd >= self.max_cost_usd:
            return f"max_cost_usd exceeded ({usage.cost_usd:.4f} >= {self.max_cost_usd:.4f})"
        if self.max_wall_seconds is not None and elapsed >= self.max_wall_seconds:
            return f"max_wall_seconds exceeded ({elapsed:.2f}s >= {self.max_wall_seconds:.2f}s)"
        return None


@dataclass(slots=True)
class Provenance:
    agent_id: str
    session_id: str = ""
    run_id: str = ""
    source: str = "agent"
    evidence: str = ""
    timestamp: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return {
            "agent_id": self.agent_id,
            "session_id": self.session_id,
            "run_id": self.run_id,
            "source": self.source,
            "evidence": self.evidence,
            "timestamp": self.timestamp,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Provenance:
        return cls(
            agent_id=data.get("agent_id", ""),
            session_id=data.get("session_id", ""),
            run_id=data.get("run_id", ""),
            source=data.get("source", "agent"),
            evidence=data.get("evidence", ""),
            timestamp=float(data.get("timestamp", time.time())),
        )


@dataclass(slots=True)
class StreamEvent:
    """Uniform event envelope shared across EventBus, L1 log, and SSE stream."""

    type: str
    run_id: str
    agent_id: str
    session_id: str
    data: dict[str, Any] = field(default_factory=dict)
    seq: int = 0
    durable: bool = False
    timestamp: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return {
            "seq": self.seq,
            "type": self.type,
            "run_id": self.run_id,
            "agent_id": self.agent_id,
            "session_id": self.session_id,
            "data": self.data,
            "ts": self.timestamp,
        }


@dataclass(slots=True)
class RunResult:
    run_id: str
    agent_id: str
    session_id: str
    status: RunStatus
    output: str
    steps: int = 0
    usage: Usage = field(default_factory=Usage)
    error: str | None = None
    messages: list[Message] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "agent_id": self.agent_id,
            "session_id": self.session_id,
            "status": str(self.status),
            "output": self.output,
            "steps": self.steps,
            "usage": self.usage.to_dict(),
            "error": self.error,
            "metadata": self.metadata,
        }
