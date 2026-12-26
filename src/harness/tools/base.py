# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/tools/base.py - ToolSpec dataclass, @tool decorator, and lightweight JSON schema generation.

"""ToolSpec dataclass, @tool decorator, and lightweight JSON schema generation."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
import inspect
from typing import Any, get_type_hints

_TYPE_MAP: dict[Any, str] = {
    str: "string",
    int: "integer",
    float: "number",
    bool: "boolean",
    list: "array",
    dict: "object",
}


def _schema_for_callable(fn: Callable[..., Any]) -> dict[str, Any]:
    sig = inspect.signature(fn)
    try:
        hints = get_type_hints(fn)
    except Exception:
        hints = {}
    props: dict[str, Any] = {}
    required: list[str] = []
    for name, param in sig.parameters.items():
        if name in ("self", "cls"):
            continue
        ann = hints.get(name, str)
        json_type = _TYPE_MAP.get(ann, "string")
        props[name] = {"type": json_type}
        if param.default is inspect.Parameter.empty:
            required.append(name)
    return {
        "type": "object",
        "properties": props,
        "required": required,
    }


@dataclass(slots=True)
class ToolSpec:
    name: str
    fn: Callable[..., Any]
    description: str = ""
    parameters: dict[str, Any] = field(default_factory=dict)
    timeout_seconds: float = 60.0
    permission: str = "allow"  # "allow" | "deny"
    access: str = "read"  # "read" | "write" | "exec"
    is_concurrency_safe: bool | None = None
    defer_loading: bool = False

    def effective_concurrency_safe(self) -> bool:
        if self.is_concurrency_safe is not None:
            return self.is_concurrency_safe
        return self.access == "read"

    def to_openai_schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


def tool(
    fn: Callable[..., Any] | None = None,
    *,
    name: str | None = None,
    description: str | None = None,
    timeout_seconds: float = 60.0,
    permission: str = "allow",
    access: str = "read",
    is_concurrency_safe: bool | None = None,
    defer_loading: bool = False,
) -> Any:
    """Decorator turning a sync or async Python function into a ToolSpec."""

    def _wrap(func: Callable[..., Any]) -> ToolSpec:
        return ToolSpec(
            name=name or func.__name__,
            fn=func,
            description=description or (inspect.getdoc(func) or "").strip(),
            parameters=_schema_for_callable(func),
            timeout_seconds=timeout_seconds,
            permission=permission,
            access=access,
            is_concurrency_safe=is_concurrency_safe,
            defer_loading=defer_loading,
        )

    if fn is not None:
        return _wrap(fn)
    return _wrap
