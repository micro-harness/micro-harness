# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/tools/extra_tools.py - Composed extra tools facade (SleepTool, PlanModeTool, NotebookEditTool).

"""Additional harness tools (`schedule_wakeup`, `enter_plan_mode`, `exit_plan_mode`, `notebook_edit`, `sleep_wait`).

Individual tool implementations live in their dedicated folders:
- `SleepTool/` (`schedule_wakeup`, `sleep_wait`)
- `PlanModeTool/` (`enter_plan_mode`, `exit_plan_mode`)
- `NotebookEditTool/` (`notebook_edit`)
"""

from __future__ import annotations

import pathlib
from typing import Any

from .NotebookEditTool import make_notebook_edit_tool
from .PlanModeTool import make_plan_mode_tools
from .SleepTool import make_sleep_tools
from .base import ToolSpec


def make_extra_tools(
    workspace_root: pathlib.Path,
    *,
    runtime: Any = None,
    session_id: str = "default",
) -> tuple[ToolSpec, ...]:
    """Expose `schedule_wakeup`, `enter_plan_mode`, `exit_plan_mode`, `notebook_edit`, and `sleep_wait`."""
    schedule_wakeup, sleep_wait = make_sleep_tools(runtime=runtime, session_id=session_id)
    enter_plan_mode, exit_plan_mode = make_plan_mode_tools(runtime=runtime, session_id=session_id)
    notebook_edit = make_notebook_edit_tool(workspace_root)
    return (schedule_wakeup, enter_plan_mode, exit_plan_mode, notebook_edit, sleep_wait)


__all__ = ["make_extra_tools"]
