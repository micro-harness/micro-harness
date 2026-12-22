# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/architectures/base.py - Base Architecture ABC for pluggable reasoning strategies.

"""Base Architecture ABC for pluggable reasoning strategies."""

from __future__ import annotations

from abc import ABC, abstractmethod

from ..core.context import ExecutionContext
from ..core.types import RunResult


class Architecture(ABC):
    """Strategy interface decoupling agent identity from reasoning loop."""

    name: str = "custom"

    @abstractmethod
    async def execute(self, ctx: ExecutionContext) -> RunResult:
        """Execute a run inside `ctx` and return a RunResult."""
