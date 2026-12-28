# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/core/settings.py - Hierarchical settings.json loader, permission rules, and shell hooks.

"""Hierarchical settings (`settings.json` + `.mh/settings.json`)."""

from __future__ import annotations

import fnmatch
import json
import os
import pathlib
import subprocess
from typing import Any

from .hooks import HookDecision, HookRegistry
from .types import ToolCall, ToolResult

_TOOL_ALIASES: dict[str, tuple[str, ...]] = {
    "bash": ("run_shell", "shell_job"),
    "run_shell": ("run_shell",),
    "read": ("read_file", "read_files"),
    "read_file": ("read_file", "read_files"),
    "edit": ("edit_file", "multi_edit", "apply_patch"),
    "edit_file": ("edit_file", "multi_edit", "apply_patch"),
    "write": ("write_file",),
    "write_file": ("write_file",),
    "glob": ("glob_files",),
    "grep": ("grep_text",),
    "webfetch": ("web_fetch",),
    "websearch": ("web_search",),
}


def _match_rule(rule: str, call: ToolCall) -> bool:
    """Match a permission rule such as `Bash(rm -rf *)` or `Read(.env*)`."""
    s = (rule or "").strip()
    if not s:
        return False
    if "(" in s and s.endswith(")"):
        head, inner = s.split("(", 1)
        pattern = inner[:-1].strip()
    else:
        head, pattern = s, "*"

    head_l = head.strip().lower()
    targets = _TOOL_ALIASES.get(head_l, (head_l,))
    if call.name.lower() not in targets:
        return False
    if pattern == "*" or not pattern:
        return True

    args = call.arguments or {}
    candidates = [
        str(args.get("command") or ""),
        str(args.get("path") or args.get("file_path") or ""),
        str(args.get("url") or ""),
        str(args.get("pattern") or args.get("query") or ""),
    ]
    return any(c and fnmatch.fnmatch(c, pattern) for c in candidates)


class SettingsManager:
    """Loads merged settings from `~/.micro_harness/settings.json`, `.claude/settings*.json`, and `.mh/settings.json`."""

    def __init__(
        self,
        *,
        storage_dir: pathlib.Path | None = None,
        workspace_root: pathlib.Path | None = None,
    ) -> None:
        self.storage_dir = storage_dir
        self.workspace_root = workspace_root
        self.data: dict[str, Any] = {}
        self.reload()

    def _candidate_files(self) -> list[pathlib.Path]:
        files: list[pathlib.Path] = []
        home = pathlib.Path.home()
        files.append(home / ".claude" / "settings.json")
        files.append(home / ".micro_harness" / "settings.json")
        if self.storage_dir is not None:
            files.append(self.storage_dir / "settings.json")
        if self.workspace_root is not None:
            ws = self.workspace_root.resolve()
            files.append(ws / ".claude" / "settings.json")
            files.append(ws / ".claude" / "settings.local.json")
            files.append(ws / ".mh" / "settings.json")
        return files

    def reload(self) -> dict[str, Any]:
        merged: dict[str, Any] = {
            "permissions": {"allow": [], "deny": []},
            "additionalDirectories": [],
            "hooks": {"PreToolUse": [], "PostToolUse": []},
            "outputStyle": "default",
        }
        for path in self._candidate_files():
            if not path.is_file():
                continue
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                continue
            if not isinstance(raw, dict):
                continue
            perms = raw.get("permissions")
            if isinstance(perms, dict):
                for key in ("allow", "deny"):
                    vals = perms.get(key)
                    if isinstance(vals, list):
                        merged["permissions"][key].extend(str(x) for x in vals if str(x).strip())
            add_dirs = raw.get("additionalDirectories")
            if isinstance(add_dirs, list):
                merged["additionalDirectories"].extend(str(x) for x in add_dirs if str(x).strip())
            hooks = raw.get("hooks")
            if isinstance(hooks, dict):
                for hkey in ("PreToolUse", "PostToolUse"):
                    hvals = hooks.get(hkey)
                    if isinstance(hvals, list):
                        merged["hooks"][hkey].extend(hvals)
            if isinstance(raw.get("outputStyle"), str) and raw["outputStyle"].strip():
                merged["outputStyle"] = raw["outputStyle"].strip()
        self.data = merged
        return merged

    def _project_settings_path(self) -> pathlib.Path:
        if self.workspace_root is not None:
            return self.workspace_root.resolve() / ".mh" / "settings.json"
        if self.storage_dir is not None:
            return self.storage_dir.resolve() / "settings.json"
        return pathlib.Path.home() / ".micro_harness" / "settings.json"

    def save_project_patch(self, patch: dict[str, Any]) -> pathlib.Path:
        target = self._project_settings_path()
        target.parent.mkdir(parents=True, exist_ok=True)
        existing: dict[str, Any] = {}
        if target.is_file():
            try:
                existing = json.loads(target.read_text(encoding="utf-8"))
            except Exception:
                existing = {}
        for k, v in patch.items():
            existing[k] = v
        target.write_text(json.dumps(existing, indent=2), encoding="utf-8")
        self.reload()
        return target

    def add_directory(self, directory: str) -> pathlib.Path:
        resolved = str(pathlib.Path(directory).resolve())
        dirs = list(dict.fromkeys([*self.additional_directories(), resolved]))
        self.save_project_patch({"additionalDirectories": dirs})
        return pathlib.Path(resolved)

    def update_permission_rule(self, kind: str, rule: str, *, remove: bool = False) -> list[str]:
        """Add or remove an exact project-level permission rule and return the merged list."""
        key = kind.strip().lower()
        if key not in ("allow", "deny"):
            raise ValueError("Permission rule kind must be 'allow' or 'deny'.")
        value = rule.strip()
        if not value:
            raise ValueError("Permission rule cannot be empty.")

        target = self._project_settings_path()
        raw: dict[str, Any] = {}
        if target.is_file():
            try:
                loaded = json.loads(target.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    raw = loaded
            except Exception:
                raw = {}
        permissions = raw.get("permissions")
        if not isinstance(permissions, dict):
            permissions = {}
        current = permissions.get(key)
        rules = [str(item) for item in current if isinstance(item, str)] if isinstance(current, list) else []

        if remove:
            rules = [item for item in rules if item != value]
        elif value not in rules:
            rules.append(value)

        if rules:
            permissions[key] = rules
        else:
            permissions.pop(key, None)
        if permissions:
            raw["permissions"] = permissions
        else:
            raw.pop("permissions", None)

        target.parent.mkdir(parents=True, exist_ok=True)
        temp = target.with_suffix(target.suffix + ".tmp")
        temp.write_text(json.dumps(raw, indent=2) + "\n", encoding="utf-8")
        temp.replace(target)
        self.reload()
        return list(self.data.get("permissions", {}).get(key, []))

    def additional_directories(self) -> list[str]:
        return list(self.data.get("additionalDirectories") or [])

    def output_style(self) -> str:
        return str(self.data.get("outputStyle") or "default")

    def build_hook_registry(self) -> HookRegistry:
        reg = HookRegistry()
        deny_rules: list[str] = list(self.data.get("permissions", {}).get("deny", []))
        allow_rules: list[str] = list(self.data.get("permissions", {}).get("allow", []))
        pre_hooks: list[Any] = list(self.data.get("hooks", {}).get("PreToolUse", []))
        post_hooks: list[Any] = list(self.data.get("hooks", {}).get("PostToolUse", []))

        if deny_rules or allow_rules or pre_hooks:
            @reg.pre_tool_use
            def _pre(call: ToolCall) -> HookDecision:
                for rule in deny_rules:
                    if _match_rule(rule, call):
                        return HookDecision(allow=False, reason=f"Denied by settings rule: {rule}")
                for entry in pre_hooks:
                    cmd = entry.get("command") if isinstance(entry, dict) else (str(entry) if isinstance(entry, str) else "")
                    matcher = str(entry.get("matcher") or "*") if isinstance(entry, dict) else "*"
                    if not cmd:
                        continue
                    if matcher != "*" and not fnmatch.fnmatch(call.name, matcher):
                        continue
                    from .subproc import win_no_window_kwargs

                    env = {**os.environ, "MH_TOOL_NAME": call.name, "MH_TOOL_ARGS": json.dumps(call.arguments)}
                    proc = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=10, env=env, **win_no_window_kwargs())
                    if proc.returncode != 0:
                        msg = (proc.stderr or proc.stdout or "").strip() or f"PreToolUse hook exited {proc.returncode}"
                        return HookDecision(allow=False, reason=msg)
                return HookDecision(allow=True)

        if post_hooks:
            @reg.post_tool_use
            def _post(call: ToolCall, res: ToolResult) -> HookDecision:
                notes: list[str] = []
                for entry in post_hooks:
                    cmd = entry.get("command") if isinstance(entry, dict) else (str(entry) if isinstance(entry, str) else "")
                    matcher = str(entry.get("matcher") or "*") if isinstance(entry, dict) else "*"
                    if not cmd:
                        continue
                    if matcher != "*" and not fnmatch.fnmatch(call.name, matcher):
                        continue
                    env = {
                        **os.environ,
                        "MH_TOOL_NAME": call.name,
                        "MH_TOOL_OK": "1" if res.ok else "0",
                    }
                    from .subproc import win_no_window_kwargs

                    proc = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=10, env=env, **win_no_window_kwargs())
                    out = (proc.stdout or "").strip()
                    if out:
                        notes.append(out[:500])
                return HookDecision(extra_context="\n".join(notes))

        return reg
