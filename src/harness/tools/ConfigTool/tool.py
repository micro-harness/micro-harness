# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/tools/ConfigTool/tool.py - ConfigTool (`config_manage`).

"""Runtime configuration get/set tool (`config_manage`)."""

from __future__ import annotations

import json
import pathlib
from typing import Any

from ..base import ToolSpec
from .supported_settings import SUPPORTED_BOOL_SETTINGS, SUPPORTED_ENUM_SETTINGS


def make_config_tool(
    workspace_root: pathlib.Path,
    *,
    runtime: Any = None,
    session_id: str = "default",
) -> ToolSpec:
    root = workspace_root.resolve()

    async def config_manage(setting: str, value: str | bool | int | float | None = None) -> str:
        """Get or set a supported runtime setting."""
        from ...core.settings import SettingsManager

        key = (setting or "").strip()
        if not key:
            return json.dumps({"success": False, "error": "setting is required"})
        settings_mgr = SettingsManager(
            storage_dir=getattr(runtime, "_storage_path", None) if runtime is not None else None,
            workspace_root=root,
        )
        if value is None:
            cur: Any = None
            if runtime is not None and key == "thinking_depth":
                cur = getattr(runtime, "_thinking_depths", {}).get(session_id, "high")
            elif runtime is not None and key == "model":
                cur = runtime.get_active_model_override(session_id)
            elif runtime is not None and key == "permissions.defaultMode":
                cur = str(runtime.get_permission_policy(session_id).mode)
            elif key in SUPPORTED_BOOL_SETTINGS or key in SUPPORTED_ENUM_SETTINGS:
                cur = settings_mgr.data.get(key)
            else:
                return json.dumps({"success": False, "error": f"Unsupported setting: {key}"})
            return json.dumps({"success": True, "operation": "get", "setting": key, "value": cur})

        if key == "thinking_depth":
            depth = str(value).strip().lower()
            if depth not in SUPPORTED_ENUM_SETTINGS["thinking_depth"]:
                return json.dumps(
                    {"success": False, "error": f"Invalid thinking_depth: {depth} (valid: off|low|medium|high|xhigh|max)"}
                )
            if runtime is not None:
                if not hasattr(runtime, "_thinking_depths"):
                    runtime._thinking_depths = {}
                runtime._thinking_depths[session_id] = depth
        elif key == "model":
            if runtime is not None:
                runtime.set_active_model_override(session_id, str(value))
        elif key == "permissions.defaultMode":
            if runtime is not None:
                await runtime.set_permission_mode(session_id, str(value))
        elif key in SUPPORTED_BOOL_SETTINGS:
            bval = value if isinstance(value, bool) else str(value).strip().lower() in ("1", "true", "yes", "on")
            settings_mgr.save_project_patch({key: bval})
            value = bval
        elif key in SUPPORTED_ENUM_SETTINGS:
            sval = str(value).strip().lower()
            allowed = SUPPORTED_ENUM_SETTINGS[key]
            if sval not in allowed:
                return json.dumps({"success": False, "error": f"Invalid {key}: {sval} (valid: {'|'.join(allowed)})"})
            settings_mgr.save_project_patch({key: sval})
            value = sval
        else:
            return json.dumps({"success": False, "error": f"Unsupported setting: {key}"})
        return json.dumps({"success": True, "operation": "set", "setting": key, "value": value})

    return ToolSpec(
        name="config_manage",
        fn=config_manage,
        description="Get or set runtime configuration (`thinking_depth`, `model`, `permissions.defaultMode`).",
        parameters={
            "type": "object",
            "properties": {
                "setting": {"type": "string", "description": "Setting key."},
                "value": {"type": ["string", "boolean", "number"], "description": "New value (omit to get)."},
            },
            "required": ["setting"],
        },
        access="write",
        defer_loading=True,
    )
