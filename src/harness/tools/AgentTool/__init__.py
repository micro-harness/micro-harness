# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/tools/AgentTool/__init__.py - AgentTool package (subagent delegation + presets).

"""Subagent delegation, fork mode, worktree isolation, and built-in presets (`Explore`, `Plan`, `Verification`)."""

from ...swarm.delegation import SubagentDelegator, SubagentHandle
from ...swarm.presets import (
    PRESETS,
    SubagentPreset,
    build_fork_child_message,
    build_worktree_notice,
    is_in_fork_child,
    resolve_preset,
)

__all__ = [
    "PRESETS",
    "SubagentDelegator",
    "SubagentHandle",
    "SubagentPreset",
    "build_fork_child_message",
    "build_worktree_notice",
    "is_in_fork_child",
    "resolve_preset",
]
