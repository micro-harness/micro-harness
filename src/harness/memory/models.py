# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/memory/models.py - Hierarchical memory record models (L1-L4) using __slots__ dataclasses.

"""Hierarchical memory record models (L1-L4) using __slots__ dataclasses."""

from __future__ import annotations

from dataclasses import dataclass, field
import time
from typing import Any

from ..core.types import Provenance


@dataclass(slots=True)
class Episode:
    id: str
    namespace: str
    agent_id: str
    session_id: str
    kind: str
    summary: str
    outcome: str = ""
    lessons: list[str] = field(default_factory=list)
    confidence: float = 1.0
    provenance: Provenance | None = None
    occurred_at: float = field(default_factory=time.time)


@dataclass(slots=True)
class Entity:
    id: str
    namespace: str
    name: str
    entity_type: str = "concept"
    attributes: dict[str, Any] = field(default_factory=dict)
    confidence: float = 1.0
    provenance: Provenance | None = None
    valid_from: float = field(default_factory=time.time)
    valid_to: float | None = None
    forgotten_at: float | None = None


@dataclass(slots=True)
class Relation:
    id: str
    namespace: str
    src_id: str
    rel_type: str
    dst_id: str
    attributes: dict[str, Any] = field(default_factory=dict)
    confidence: float = 1.0
    provenance: Provenance | None = None
    valid_from: float = field(default_factory=time.time)
    valid_to: float | None = None
    forgotten_at: float | None = None
