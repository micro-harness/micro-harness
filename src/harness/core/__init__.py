# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/core/__init__.py - Core kernel package (lazy exports to prevent cross-domain import cycles).

"""Core kernel package."""

from __future__ import annotations

from importlib import import_module
from typing import Any

_EXPORTS: dict[str, tuple[str, str]] = {
    "Agent": (".agent", "Agent"),
    "AgentInstructionsPlugin": ("..context.instructions", "AgentInstructionsPlugin"),
    "ApprovalGate": ("..security.approval", "ApprovalGate"),
    "Budget": (".types", "Budget"),
    "ContextCompactor": ("..context.compaction", "ContextCompactor"),
    "DEFAULT_SYSTEM_PROMPT": ("..context.prompts", "DEFAULT_SYSTEM_PROMPT"),
    "Disposer": ("..extensibility.plugins", "Disposer"),
    "EventBus": (".events", "EventBus"),
    "ExecutionContext": ("..context.context", "ExecutionContext"),
    "GoalRecord": ("..services.goals", "GoalRecord"),
    "GoalStore": ("..services.goals", "GoalStore"),
    "JobManager": ("..services.jobs", "JobManager"),
    "JobRecord": ("..services.jobs", "JobRecord"),
    "Message": (".types", "Message"),
    "PLAN_MODE_CONTEXT": ("..security.plan_mode", "PLAN_MODE_CONTEXT"),
    "PRESET_META": ("..security.permissions", "PRESET_META"),
    "PermissionMode": ("..security.permissions", "PermissionMode"),
    "PermissionPolicy": ("..security.permissions", "PermissionPolicy"),
    "PlanModeGate": ("..security.plan_mode", "PlanModeGate"),
    "PluginHost": ("..extensibility.plugins", "PluginHost"),
    "Provenance": (".types", "Provenance"),
    "RepeatToolGuard": ("..security.guards", "RepeatToolGuard"),
    "Role": (".types", "Role"),
    "RunResult": (".types", "RunResult"),
    "RunStatus": (".types", "RunStatus"),
    "Runtime": (".runtime", "Runtime"),
    "SkillMeta": ("..extensibility.skills", "SkillMeta"),
    "SkillRegistry": ("..extensibility.skills", "SkillRegistry"),
    "StreamEvent": (".types", "StreamEvent"),
    "TimeContextPlugin": ("..context.time_context", "TimeContextPlugin"),
    "TimeoutPolicy": (".timeout_policy", "TimeoutPolicy"),
    "ToolCall": (".types", "ToolCall"),
    "ToolResult": (".types", "ToolResult"),
    "Usage": (".types", "Usage"),
    "derive_fallback_title": ("..services.session_title", "derive_fallback_title"),
    "find_project_root": ("..context.instructions", "find_project_root"),
    "format_duration": ("..context.time_context", "format_duration"),
    "generate_llm_title": ("..services.session_title", "generate_llm_title"),
    "make_ask_user_tool": ("..security.approval", "make_ask_user_tool"),
    "make_goal_tools": ("..services.goals", "make_goal_tools"),
    "resolve_credential": (".credentials", "resolve_credential"),
}


def __getattr__(name: str) -> Any:
    target = _EXPORTS.get(name)
    if target is not None:
        mod_name, attr_name = target
        mod = import_module(mod_name, __name__)
        val = getattr(mod, attr_name)
        globals()[name] = val
        return val
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = list(_EXPORTS.keys())
