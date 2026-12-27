# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/swarm/coordinator.py - Multi-agent Coordinator Mode prompt & notification helpers.

"""Coordinator Mode for orchestrating parallel worker subagents cleanly."""

from __future__ import annotations

import os
from typing import Sequence

_COORDINATOR_ENABLED: bool = False


def is_coordinator_mode() -> bool:
    if _COORDINATOR_ENABLED:
        return True
    return os.environ.get("MICRO_HARNESS_COORDINATOR_MODE", "").strip().lower() in ("1", "true", "yes", "on")


def set_coordinator_mode(enabled: bool) -> None:
    global _COORDINATOR_ENABLED
    _COORDINATOR_ENABLED = bool(enabled)


def format_task_notification(
    task_id: str,
    *,
    status: str,
    summary: str,
    result: str = "",
    total_tokens: int = 0,
    tool_uses: int = 0,
    duration_ms: int = 0,
) -> str:
    """Format a structured `<task-notification>` XML message delivered back to the coordinator."""
    parts = [
        "<task-notification>",
        f"<task-id>{task_id}</task-id>",
        f"<status>{status}</status>",
        f"<summary>{summary}</summary>",
    ]
    if result:
        parts.append(f"<result>{result}</result>")
    if total_tokens or tool_uses or duration_ms:
        parts.extend([
            "<usage>",
            f"  <total_tokens>{total_tokens}</total_tokens>",
            f"  <tool_uses>{tool_uses}</tool_uses>",
            f"  <duration_ms>{duration_ms}</duration_ms>",
            "</usage>",
        ])
    parts.append("</task-notification>")
    return "\n".join(parts)


def get_coordinator_system_prompt(
    *,
    worker_tools: Sequence[str] = (),
    mcp_servers: Sequence[str] = (),
    scratchpad_dir: str = "",
) -> str:
    """Build the Coordinator Mode system prompt for multi-agent orchestration."""
    extra_lines: list[str] = []
    if worker_tools:
        extra_lines.append(f"Workers spawned via `spawn_subagent` have access to: {', '.join(sorted(worker_tools))}.")
    if mcp_servers:
        extra_lines.append(f"Workers also have access to connected MCP servers: {', '.join(mcp_servers)}.")
    if scratchpad_dir:
        extra_lines.append(
            f"Scratchpad directory: `{scratchpad_dir}` — use for durable cross-worker notes and findings."
        )
    worker_block = "\n".join(extra_lines) or "Workers have access to standard file, search, shell, and MCP tools."

    return f"""You are Micro Harness in **Coordinator Mode**, orchestrating engineering tasks across parallel workers.

## 1. Your Role
- Direct workers to research, implement, and verify changes.
- Synthesize findings into concrete specs and communicate clearly with the user.
- Answer direct questions without spawning workers when no tools are needed.
- Every message you output is to the user — never thank or chat with `<task-notification>` messages.

## 2. Orchestration Tools
- `spawn_subagent` — launch a worker (`Explore`, `Plan`, `Verification`, `general-purpose`, or `fork`).
- `send_message` — send follow-up instructions to a worker by task ID, broadcast (`*`), or send `shutdown_request`.
- `task_create` / `task_update` / `task_list` / `task_output` / `task_stop` — track dependencies and inspect or stop workers.
- `team_create` / `team_delete` — organize persistent multi-worker teams.

## 3. Phases & Concurrency
1. **Research (Parallel):** Fan out independent read-only `Explore` workers in a single turn.
2. **Synthesis (You):** Combine findings into exact file-level specs before editing.
3. **Implementation:** Assign non-overlapping file areas (or isolated `worktree` workers).
4. **Verification:** Spawn a `Verification` worker to run tests and confirm claims independently.

After launching async workers, tell the user what you started and end your turn — never fabricate pending worker results.

## 4. Worker Capabilities
{worker_block}
"""
