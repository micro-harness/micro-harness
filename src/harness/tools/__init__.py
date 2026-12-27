# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/tools/__init__.py - Tool runtime package.

"""Tool runtime package organized by per-tool folders (with lazy exports for zero cold-import overhead)."""

from __future__ import annotations

from importlib import import_module
from typing import Any

from .base import ToolSpec, tool
from .fs import make_fs_tools
from .registry import ToolRegistry
from .shell import make_shell_tool
from .spill import SpillStore
from .todo import TodoItem, TodoStore, make_todo_tools

_LAZY_EXPORTS: dict[str, tuple[str, str]] = {
    "AutomationManager": (".CronTool", "AutomationManager"),
    "AutomationRecord": (".CronTool", "AutomationRecord"),
    "PRESETS": (".AgentTool", "PRESETS"),
    "SubagentDelegator": (".AgentTool", "SubagentDelegator"),
    "SubagentHandle": (".AgentTool", "SubagentHandle"),
    "SubagentPreset": (".AgentTool", "SubagentPreset"),
    "connect_mcp_servers": (".MCPTool", "connect_mcp_servers"),
    "load_auto_memory_context": (".MemoryTool", "load_auto_memory_context"),
    "make_brief_tool": (".BriefTool", "make_brief_tool"),
    "make_browser_tools": (".BrowserTool", "make_browser_tools"),
    "make_builtin_web_search_tool": (".WebTools", "make_builtin_web_search_tool"),
    "make_code_mode_tool": (".CodeModeTool", "make_code_mode_tool"),
    "make_config_tool": (".ConfigTool", "make_config_tool"),
    "make_create_worktree_tool": (".WorktreeTool", "make_create_worktree_tool"),
    "make_exit_worktree_tool": (".WorktreeTool", "make_exit_worktree_tool"),
    "make_file_edit_tools": (".FileEditTool", "make_file_edit_tools"),
    "make_file_read_tools": (".FileReadTool", "make_file_read_tools"),
    "make_file_write_tools": (".FileWriteTool", "make_file_write_tools"),
    "make_genui_tools": (".GenUITool", "make_genui_tools"),
    "make_glob_tool": (".GlobTool", "make_glob_tool"),
    "make_grep_tool": (".GrepTool", "make_grep_tool"),
    "make_interaction_tools": (".AskUserQuestionTool", "make_interaction_tools"),
    "make_lsp_tools": (".LSPTool", "make_lsp_tools"),
    "make_mcp_resource_tools": (".MCPTool", "make_mcp_resource_tools"),
    "make_memory_tools": (".MemoryTool", "make_memory_tools"),
    "make_monitor_tool": (".MonitorTool", "make_monitor_tool"),
    "make_notebook_edit_tool": (".NotebookEditTool", "make_notebook_edit_tool"),
    "make_plan_mode_tools": (".PlanModeTool", "make_plan_mode_tools"),
    "make_repl_tools": (".REPLTool", "make_repl_tools"),
    "make_send_message_tool": (".SendMessageTool", "make_send_message_tool"),
    "make_send_user_file_tool": (".SendUserFileTool", "make_send_user_file_tool"),
    "make_shell_tools": (".BashTool", "make_shell_tools"),
    "make_sleep_tools": (".SleepTool", "make_sleep_tools"),
    "make_snip_tool": (".SnipTool", "make_snip_tool"),
    "make_task_tools": (".TaskTools", "make_task_tools"),
    "make_team_tools": (".TeamTools", "make_team_tools"),
    "make_tool_search_tool": (".ToolSearchTool", "make_tool_search_tool"),
    "make_verify_plan_tool": (".VerifyPlanExecutionTool", "make_verify_plan_tool"),
    "make_web_fetch_tool": (".WebTools", "make_web_fetch_tool"),
    "make_web_search_tool": (".WebTools", "make_web_search_tool"),
    "make_workflow_tool": (".WorkflowTool", "make_workflow_tool"),
    "make_worktree_tools": (".WorktreeTool", "make_worktree_tools"),
    "mount_mcp_tools": (".MCPTool", "mount_mcp_tools"),
}


def __getattr__(name: str) -> Any:
    target = _LAZY_EXPORTS.get(name)
    if target is not None:
        mod_name, attr_name = target
        mod = import_module(mod_name, __name__)
        val = getattr(mod, attr_name)
        globals()[name] = val
        return val
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "SpillStore",
    "TodoItem",
    "TodoStore",
    "ToolRegistry",
    "ToolSpec",
    "make_fs_tools",
    "make_shell_tool",
    "make_todo_tools",
    "tool",
    *_LAZY_EXPORTS.keys(),
]
