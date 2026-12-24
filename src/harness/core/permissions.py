# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/core/permissions.py - Permission / sandbox access modes adapted from deepseek-harness.

"""Permission / sandbox access modes adapted from deepseek-harness.

Informed by:
- packages/interaction/permission-presets (named user-facing modes)
- packages/sandbox/sandbox-policy (per-session override, workspace containment,
  disposer-based register_writable_root, and concise model-visible policy note)
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
import pathlib
from typing import Any

from .plugins import Disposer, PluginHost
from .types import ToolCall, ToolResult


class PermissionMode(StrEnum):
    READ_ONLY = "read-only"
    WORKSPACE_WRITE = "workspace-write"
    FULL_ACCESS = "full-access"


PRESET_META: dict[PermissionMode, dict[str, str]] = {
    PermissionMode.READ_ONLY: {
        "label": "Read Only",
        "description": "Read and inspect only; writes and destructive actions are blocked.",
        "approval": "ask",
    },
    PermissionMode.WORKSPACE_WRITE: {
        "label": "Workspace Write",
        "description": "Read anywhere and write only inside the session workspace root.",
        "approval": "ask",
    },
    PermissionMode.FULL_ACCESS: {
        "label": "Full access",
        "description": "Unrestricted file and tool access without sandbox boundaries.",
        "approval": "never",
    },
}

_PATH_ARG_KEYS = ("path", "file_path", "filepath", "dest", "destination", "directory", "dir")


def parse_permission_mode(value: str | PermissionMode) -> PermissionMode:
    if isinstance(value, PermissionMode):
        return value
    norm = value.strip().lower().replace("_", "-").replace(" ", "-")
    for mode in PermissionMode:
        if mode.value == norm:
            return mode
    raise ValueError(
        f"Invalid permission mode {value!r}. Valid modes: {[m.value for m in PermissionMode]}"
    )


@dataclass(slots=True)
class PermissionPolicy:
    """Resolved per-session access policy."""

    mode: PermissionMode = PermissionMode.WORKSPACE_WRITE
    workspace_root: pathlib.Path = field(default_factory=lambda: pathlib.Path.cwd().resolve())
    additional_writable_roots: list[pathlib.Path] = field(default_factory=list)

    def register_writable_root(self, directory: str | pathlib.Path) -> Disposer:
        """Grant write access to an extra absolute directory under `workspace-write`."""
        resolved = pathlib.Path(directory).resolve()
        self.additional_writable_roots.append(resolved)

        def _dispose() -> None:
            try:
                self.additional_writable_roots.remove(resolved)
            except ValueError:
                pass

        return _dispose

    def is_within_writable_root(self, target: str | pathlib.Path) -> bool:
        try:
            resolved = pathlib.Path(target).resolve()
        except OSError:
            return False
        if resolved.is_relative_to(self.workspace_root):
            return True
        return any(resolved.is_relative_to(root) for root in self.additional_writable_roots)

    def check_access(self, *, access: str = "read", paths: list[str] | None = None) -> tuple[bool, str]:
        """Return `(allowed, reason)` for a tool call."""
        kind = access.lower()
        if self.mode == PermissionMode.FULL_ACCESS:
            return True, ""

        if self.mode == PermissionMode.READ_ONLY:
            if kind in ("write", "exec"):
                return False, f"PERMISSION_DENIED: mode=read-only blocks {kind!r} tool execution."
            return True, ""

        # WORKSPACE_WRITE
        if kind == "write" and paths:
            for raw in paths:
                if not self.is_within_writable_root(raw):
                    return (
                        False,
                        f"PERMISSION_DENIED: mode=workspace-write blocks write outside workspace ({raw!r}).",
                    )
        return True, ""

    def context_note(self) -> str:
        """Compact model-visible policy line (mirrors deepseek-harness `sandbox:policy`)."""
        if self.mode == PermissionMode.READ_ONLY:
            return f"[Permission mode: Read Only] Workspace: {self.workspace_root} (writes blocked)."
        if self.mode == PermissionMode.FULL_ACCESS:
            return f"[Permission mode: Full access] Workspace: {self.workspace_root} (unrestricted)."
        extra = ""
        if self.additional_writable_roots:
            extra = " Extra writable: " + ", ".join(str(p) for p in self.additional_writable_roots)
        return f"[Permission mode: Workspace Write] Writable root: {self.workspace_root}.{extra}"

    def to_dict(self) -> dict[str, Any]:
        meta = PRESET_META[self.mode]
        return {
            "mode": str(self.mode),
            "label": meta["label"],
            "approval": meta["approval"],
            "workspace_root": str(self.workspace_root),
            "additional_writable_roots": [str(p) for p in self.additional_writable_roots],
        }


def extract_paths(arguments: dict[str, Any]) -> list[str]:
    found: list[str] = []
    for k in _PATH_ARG_KEYS:
        val = arguments.get(k)
        if isinstance(val, str) and val:
            found.append(val)
    paths_val = arguments.get("paths")
    if isinstance(paths_val, list):
        for item in paths_val:
            if isinstance(item, str) and item:
                found.append(item)
    edits_val = arguments.get("edits")
    if isinstance(edits_val, list):
        for item in edits_val:
            if isinstance(item, dict):
                p = item.get("path")
                if isinstance(p, str) and p:
                    found.append(p)
    return found


def attach_permission_guard(
    plugins: PluginHost,
    policy_getter: Callable[[], PermissionPolicy],
    access_lookup: Callable[[str], str],
    *,
    priority: int = 100,
) -> Disposer:
    """Attach a `tools/execute` waterfall guard enforcing the active PermissionPolicy."""

    async def _guard(call: ToolCall, nxt: Callable[[Any], Any]) -> Any:
        policy = policy_getter()
        access = access_lookup(call.name)
        paths = extract_paths(call.arguments)
        allowed, reason = policy.check_access(access=access, paths=paths)
        if not allowed:
            return ToolResult(call_id=call.id, name=call.name, content="", ok=False, error=reason)
        return await nxt(call)

    return plugins.hook("tools/execute", _guard, priority=priority)
