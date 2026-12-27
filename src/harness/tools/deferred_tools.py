# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/tools/deferred_tools.py - Composed deferred tools facade.

"""Deferred built-in runtime tools composed from per-tool packages:

- `ConfigTool/` (`config_manage`)
- `WorktreeTool/` (`exit_worktree`)
- `TaskTools/` (`task_create`, `task_get`, `task_list`, `task_update`, `task_output`, `task_stop`)
- `TeamTools/` (`team_create`, `team_delete`)
- `SendMessageTool/` (`send_message`)
- `MCPTool/` (`list_mcp_resources`, `read_mcp_resource`)
- `MonitorTool/` (`monitor`)
- `BriefTool/` (`brief_user`)
"""

from __future__ import annotations

import pathlib
from typing import Any

from .BriefTool import make_brief_tool
from .ConfigTool import make_config_tool
from .MCPTool.resources import make_mcp_resource_tools
from .MonitorTool import make_monitor_tool
from .REPLTool import make_repl_tools
from .SendMessageTool import make_send_message_tool
from .SendUserFileTool import make_send_user_file_tool
from .SnipTool import make_snip_tool
from .TaskTools import make_task_tools
from .TeamTools import make_team_tools
from .VerifyPlanExecutionTool import make_verify_plan_tool
from .WorkflowTool import make_workflow_tool
from .WorktreeTool import make_exit_worktree_tool
from .base import ToolSpec
from .shared.state import _IMAGE_EXTS, _MAILBOX, _TASKS, _TEAMS


def make_deferred_tools(
    workspace_root: pathlib.Path,
    *,
    runtime: Any = None,
    session_id: str = "default",
    mcp_clients: list[Any] | None = None,
) -> tuple[ToolSpec, ...]:
    """Return deferred ToolSpecs for Config, ExitWorktree, Task*, Team*, SendMessage, McpResource*, Monitor, Brief, REPL, SendUserFile, Snip, VerifyPlan, and Workflow."""
    return (
        make_config_tool(workspace_root, runtime=runtime, session_id=session_id),
        make_exit_worktree_tool(workspace_root),
        *make_task_tools(runtime=runtime, session_id=session_id),
        *make_team_tools(runtime=runtime),
        make_send_message_tool(runtime=runtime, session_id=session_id),
        *make_mcp_resource_tools(mcp_clients=mcp_clients),
        make_monitor_tool(workspace_root),
        make_brief_tool(workspace_root, runtime=runtime, session_id=session_id),
        *make_repl_tools(workspace_root, session_id=session_id),
        make_send_user_file_tool(workspace_root, runtime=runtime, session_id=session_id),
        make_snip_tool(runtime=runtime, session_id=session_id),
        make_verify_plan_tool(workspace_root),
        make_workflow_tool(runtime=runtime, session_id=session_id),
    )


__all__ = ["_IMAGE_EXTS", "_MAILBOX", "_TASKS", "_TEAMS", "make_deferred_tools"]
