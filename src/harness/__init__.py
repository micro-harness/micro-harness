# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/__init__.py - Universal, lightweight, memory-native Python agent runtime.

"""Universal, lightweight, memory-native Python agent runtime.

Top-level imports stay lazy so `import harness` stays O(1) with minimal RSS.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

__all__ = [
    "Agent",
    "Budget",
    "DEFAULT_SYSTEM_PROMPT",
    "ImageInput",
    "MiragePipeline",
    "PermissionMode",
    "Runtime",
    "Swarm",
    "tool",
    "list_providers",
    "get_provider",
]

__version__ = "0.4.20"

if TYPE_CHECKING:
    from .core.agent import Agent
    from .core.permissions import PermissionMode
    from .core.prompts import DEFAULT_SYSTEM_PROMPT
    from .core.runtime import Runtime
    from .core.types import Budget
    from .perception.mirage import ImageInput, MiragePipeline
    from .providers.catalog import get_provider, list_providers
    from .swarm.orchestrator import Swarm
    from .tools.base import tool

_LAZY_MAP: dict[str, tuple[str, str]] = {
    "Agent": (".core.agent", "Agent"),
    "Budget": (".core.types", "Budget"),
    "DEFAULT_SYSTEM_PROMPT": (".core.prompts", "DEFAULT_SYSTEM_PROMPT"),
    "ImageInput": (".perception.mirage", "ImageInput"),
    "MiragePipeline": (".perception.mirage", "MiragePipeline"),
    "PermissionMode": (".core.permissions", "PermissionMode"),
    "Runtime": (".core.runtime", "Runtime"),
    "Swarm": (".swarm.orchestrator", "Swarm"),
    "tool": (".tools.base", "tool"),
    "list_providers": (".providers.catalog", "list_providers"),
    "get_provider": (".providers.catalog", "get_provider"),
}


def __getattr__(name: str) -> Any:
    target = _LAZY_MAP.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    mod_name, attr = target
    from importlib import import_module

    module = import_module(mod_name, __package__)
    value = getattr(module, attr)
    globals()[name] = value
    return value
