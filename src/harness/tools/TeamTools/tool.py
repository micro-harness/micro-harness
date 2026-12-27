# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/tools/TeamTools/tool.py - TeamTools (`team_create`, `team_delete`).

"""Persistent multi-agent swarm team lifecycle tools (`team_create`, `team_delete`)."""

from __future__ import annotations

import json
import pathlib
import re
import time
import uuid
from typing import Any

from ..base import ToolSpec
from ..shared.state import _MAILBOX, _TEAMS


def make_team_tools(
    *,
    runtime: Any = None,
) -> tuple[ToolSpec, ...]:
    storage_dir = getattr(runtime, "_storage_path", None) if runtime is not None else None
    teams_dir = (pathlib.Path(storage_dir) / "teams") if storage_dir else None

    def _save_team(name: str) -> str:
        if teams_dir is None:
            return ""
        teams_dir.mkdir(parents=True, exist_ok=True)
        safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", name)
        tpath = teams_dir / f"{safe}.json"
        if name in _TEAMS:
            tpath.write_text(json.dumps(_TEAMS[name], indent=2), encoding="utf-8")
        return str(tpath)

    def team_create(team_name: str, description: str = "", agent_type: str = "team-lead") -> str:
        """Create a persistent multi-agent swarm team."""
        base_name = team_name.strip()
        if not base_name:
            return json.dumps({"success": False, "error": "team_name is required for team_create"})
        final_name = base_name if base_name not in _TEAMS else f"{base_name}-{uuid.uuid4().hex[:4]}"
        lead_id = f"team-lead@{final_name}"
        _TEAMS[final_name] = {
            "name": final_name,
            "description": description.strip(),
            "lead_agent_id": lead_id,
            "agent_type": (agent_type or "team-lead").strip(),
            "members": [{"agent_id": lead_id, "role": (agent_type or "team-lead").strip(), "active": True}],
            "createdAt": time.time(),
        }
        _MAILBOX.setdefault(final_name, [])
        tpath = _save_team(final_name)
        return json.dumps({
            "success": True,
            "team_name": final_name,
            "team_file_path": tpath,
            "lead_agent_id": lead_id,
            "team": _TEAMS[final_name],
        })

    def team_delete(team_name: str, force: bool = False) -> str:
        """Delete a team, its disk config, and its mailbox."""
        name = team_name.strip()
        team = _TEAMS.get(name)
        if team is None:
            return json.dumps({"success": False, "team_name": name, "error": f"Team not found: {name}"})
        active_workers = [
            m
            for m in team.get("members", [])
            if m.get("active") and not str(m.get("agent_id", "")).startswith("team-lead@")
        ]
        if active_workers and not force:
            return json.dumps({
                "success": False,
                "team_name": name,
                "error": f"Team {name!r} still has {len(active_workers)} active member(s); shut them down or pass force=true.",
            })
        _TEAMS.pop(name, None)
        _MAILBOX.pop(name, None)
        if teams_dir is not None:
            safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", name)
            (teams_dir / f"{safe}.json").unlink(missing_ok=True)
        return json.dumps({"success": True, "team_name": name})

    return (
        ToolSpec(
            name="team_create",
            fn=team_create,
            description="Create a persistent named team for coordinating multiple subagents.",
            parameters={
                "type": "object",
                "properties": {
                    "team_name": {"type": "string"},
                    "description": {"type": "string"},
                    "agent_type": {"type": "string"},
                },
                "required": ["team_name"],
            },
            access="write",
            defer_loading=True,
        ),
        ToolSpec(
            name="team_delete",
            fn=team_delete,
            description="Delete a team, its persisted config, and its mailbox.",
            parameters={
                "type": "object",
                "properties": {"team_name": {"type": "string"}, "force": {"type": "boolean"}},
                "required": ["team_name"],
            },
            access="write",
            defer_loading=True,
        ),
    )
