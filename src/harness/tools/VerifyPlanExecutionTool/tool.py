# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/tools/VerifyPlanExecutionTool/tool.py - VerifyPlanExecutionTool (`verify_plan_execution`).

"""Automated plan-vs-diff and test-command verification tool (`verify_plan_execution`)."""

from __future__ import annotations

import json
import os
import pathlib
import subprocess
from typing import Any

from ..base import ToolSpec


def make_verify_plan_tool(workspace_root: pathlib.Path) -> ToolSpec:
    root = workspace_root.resolve()

    def verify_plan_execution(
        expected_files: list[str] | None = None,
        verify_command: str = "",
        plan_summary: str = "",
    ) -> str:
        """Verify that expected files exist/changed and optional `verify_command` exits 0."""
        checked: list[dict[str, Any]] = []
        missing: list[str] = []
        for raw in expected_files or []:
            cand = pathlib.Path(raw)
            fpath = cand.resolve() if cand.is_absolute() else (root / cand).resolve()
            exists = fpath.exists()
            checked.append({"path": raw, "exists": exists, "size": fpath.stat().st_size if fpath.is_file() else 0})
            if not exists:
                missing.append(raw)

        from ...core.subproc import win_no_window_kwargs

        git_status = ""
        try:
            gp = subprocess.run(
                ["git", "--no-optional-locks", "status", "--short"],
                cwd=str(root),
                capture_output=True,
                text=True,
                timeout=10.0,
                errors="replace",
                **win_no_window_kwargs(),
            )
            if gp.returncode == 0:
                git_status = gp.stdout.strip()[:3000]
        except Exception:
            pass

        cmd_ok = True
        cmd_exit = 0
        cmd_output = ""
        if (verify_command or "").strip():
            argv = (
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", verify_command.strip()]
                if os.name == "nt"
                else ["sh", "-c", verify_command.strip()]
            )
            try:
                proc = subprocess.run(
                    argv,
                    cwd=str(root),
                    capture_output=True,
                    text=True,
                    timeout=60.0,
                    errors="replace",
                    **win_no_window_kwargs(),
                )
                cmd_exit = proc.returncode
                cmd_ok = proc.returncode == 0
                cmd_output = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()[-3000:]
            except subprocess.TimeoutExpired:
                cmd_ok = False
                cmd_exit = -1
                cmd_output = "Verification command timed out after 60s."

        passed = (len(missing) == 0) and cmd_ok
        return json.dumps({
            "passed": passed,
            "plan_summary": plan_summary[:300],
            "checked_files": checked,
            "missing_files": missing,
            "git_status": git_status,
            "verify_command": verify_command,
            "verify_exit_code": cmd_exit,
            "verify_output": cmd_output,
        })

    return ToolSpec(
        name="verify_plan_execution",
        fn=verify_plan_execution,
        description="Verify implemented plan changes against expected files, git status, and an optional test/build command.",
        parameters={
            "type": "object",
            "properties": {
                "expected_files": {"type": "array", "items": {"type": "string"}, "description": "Files expected to exist after implementation."},
                "verify_command": {"type": "string", "description": "Optional test or build command that must exit 0."},
                "plan_summary": {"type": "string", "description": "Short summary of the plan being verified."},
            },
            "required": [],
        },
        access="exec",
        defer_loading=True,
    )
