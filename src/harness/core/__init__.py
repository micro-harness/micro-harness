# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/core/__init__.py - Core kernel package.

"""Core kernel package."""

from .agent import Agent
from .approval import ApprovalGate, make_ask_user_tool
from .compaction import ContextCompactor
from .context import ExecutionContext
from .credentials import resolve_credential
from .events import EventBus
from .goals import GoalRecord, GoalStore, make_goal_tools
from .guards import RepeatToolGuard
from .instructions import AgentInstructionsPlugin, find_project_root
from .jobs import JobManager, JobRecord
from .permissions import PRESET_META, PermissionMode, PermissionPolicy
from .plan_mode import PLAN_MODE_CONTEXT, PlanModeGate
from .plugins import Disposer, PluginHost
from .prompts import DEFAULT_SYSTEM_PROMPT
from .runtime import Runtime
from .session_title import derive_fallback_title, generate_llm_title
from .skills import SkillMeta, SkillRegistry
from .time_context import TimeContextPlugin, format_duration
from .timeout_policy import TimeoutPolicy
from .types import Budget, Message, Provenance, Role, RunResult, RunStatus, StreamEvent, ToolCall, ToolResult, Usage

__all__ = [
    "Agent",
    "AgentInstructionsPlugin",
    "Budget",
    "ContextCompactor",
    "DEFAULT_SYSTEM_PROMPT",
    "Disposer",
    "EventBus",
    "ExecutionContext",
    "JobManager",
    "JobRecord",
    "Message",
    "PRESET_META",
    "PermissionMode",
    "PermissionPolicy",
    "PluginHost",
    "Provenance",
    "RepeatToolGuard",
    "Role",
    "RunResult",
    "RunStatus",
    "Runtime",
    "SkillMeta",
    "SkillRegistry",
    "derive_fallback_title",
    "generate_llm_title",
    "resolve_credential",
    "StreamEvent",
    "TimeContextPlugin",
    "ToolCall",
    "ToolResult",
    "Usage",
    "format_duration",
]
