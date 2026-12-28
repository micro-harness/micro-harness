# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/context/context.py - ExecutionContext holding L0 working memory, token meter, and event helpers.

"""ExecutionContext holding L0 working memory, token meter, and event helpers."""

from __future__ import annotations

import asyncio
from collections import deque
from dataclasses import dataclass, field
import pathlib
import time
from typing import Any

from ..core.events import EventBus
from ..extensibility.plugins import PluginHost
from ..core.types import Budget, Message, Role, StreamEvent, Usage


def estimate_tokens(text: str) -> int:
    """Fast O(1) heuristic (~4 chars/token) to avoid tokenizer startup bloat."""
    return (len(text) + 3) // 4


_GIT_STATUS_CACHE: dict[str, tuple[float, str]] = {}
_MAX_STATUS_CHARS = 2000


def get_git_status(workspace_root: pathlib.Path | str | None, *, ttl_s: float = 300.0) -> str:
    """Memoized git status snapshot (branch, main branch, user, short status, recent commits)."""
    if workspace_root is None:
        return ""
    ws = pathlib.Path(workspace_root).resolve()
    if not (ws / ".git").exists():
        return ""
    key = str(ws)
    now = time.monotonic()
    cached = _GIT_STATUS_CACHE.get(key)
    if cached is not None and (now - cached[0]) < ttl_s:
        return cached[1]
    import subprocess
    from ..core.subproc import win_no_window_kwargs

    def _run_git(*args: str) -> str:
        try:
            proc = subprocess.run(
                ["git", "--no-optional-locks", *args],
                cwd=key,
                capture_output=True,
                text=True,
                timeout=3.0,
                errors="replace",
                **win_no_window_kwargs(),
            )
            return proc.stdout.strip() if proc.returncode == 0 else ""
        except Exception:
            return ""

    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=5) as pool:
        f_branch = pool.submit(_run_git, "rev-parse", "--abbrev-ref", "HEAD")
        f_main = pool.submit(_run_git, "symbolic-ref", "refs/remotes/origin/HEAD")
        f_user = pool.submit(_run_git, "config", "user.name")
        f_status = pool.submit(_run_git, "status", "--short")
        f_log = pool.submit(_run_git, "log", "--oneline", "-n", "5")
        branch = f_branch.result()
        main_ref = f_main.result()
        user_name = f_user.result()
        status = f_status.result()
        log = f_log.result()
    main_branch = main_ref.rsplit("/", 1)[-1] if main_ref else "main"
    if len(status) > _MAX_STATUS_CHARS:
        status = (
            status[:_MAX_STATUS_CHARS]
            + '\n... (truncated because it exceeds 2k characters. If you need more information, run "git status" using run_shell)'
        )
    parts: list[str] = [
        "This is the git status at the start of the conversation. Note that this status is a snapshot in time, and will not update during the conversation."
    ]
    if branch:
        parts.append(f"Current branch: {branch}")
    parts.append(f"Main branch (you will usually use this for PRs): {main_branch}")
    if user_name:
        parts.append(f"Git user: {user_name}")
    parts.append(f"Status:\n{status or '(clean)'}")
    if log:
        parts.append(f"Recent commits:\n{log}")
    rendered = "\n\n".join(parts)
    _GIT_STATUS_CACHE[key] = (now, rendered)
    return rendered


@dataclass(slots=True)
class ExecutionContext:
    """Per-run execution handle passed to Architectures and tools."""

    run_id: str
    agent_id: str
    session_id: str
    model: Any
    instructions: str
    budget: Budget
    tools: Any
    event_bus: EventBus
    plugins: PluginHost
    memory: Any = None
    spill: Any = None
    permission_policy: Any = None
    time_context: Any = None
    client_time_zone: str | None = None
    agent_instructions: Any = None
    workspace_root: Any = None
    repeat_guard: Any = None
    cancel_event: asyncio.Event = field(default_factory=asyncio.Event)
    steer_event: asyncio.Event = field(default_factory=asyncio.Event)
    messages: deque[Message] = field(default_factory=lambda: deque(maxlen=256))
    usage: Usage = field(default_factory=Usage)
    steps: int = 0
    started_at: float = field(default_factory=time.monotonic)
    variables: dict[str, Any] = field(default_factory=dict)
    event_payload: dict[str, Any] | None = None
    active_model_spec: str = ""
    model_resolver: Any = None
    skill_queue_getter: Any = None
    steer_queue_getter: Any = None

    @property
    def elapsed(self) -> float:
        return time.monotonic() - self.started_at

    @property
    def cancelled(self) -> bool:
        return self.cancel_event.is_set()

    def check_budget(self) -> str | None:
        return self.budget.check(steps=self.steps, usage=self.usage, elapsed=self.elapsed)

    def working_tokens(self) -> int:
        return sum(estimate_tokens(m.content) for m in self.messages)

    def add_message(self, msg: Message) -> None:
        self.messages.append(msg)

    def build_runtime_context_sections(self, recalled_context: str = "") -> list[dict[str, str]]:
        """Build ordered Step-1 environment, gitStatus, currentDate, permissions, skills, and budget sections."""
        from datetime import date
        import os
        import platform
        import sys

        sections: list[dict[str, str]] = []
        env_lines: list[str] = ["# Environment", "You have been invoked in the following environment:"]
        if self.workspace_root is not None:
            ws = pathlib.Path(self.workspace_root)
            is_git = "true" if (ws / ".git").exists() else "false"
            env_lines.append(f" - Primary working directory: {ws}")
            env_lines.append(f" - Is a git repository: {is_git}")
        env_lines.append(f" - Platform: {sys.platform}")
        if os.name == "nt":
            from ..tools.shell import find_git_bash

            if find_git_bash():
                env_lines.append(" - Shell: bash")
            else:
                env_lines.append(" - Shell: powershell")
        env_lines.append(f" - OS Version: {platform.system()} {platform.release()}")
        mem_dir = self.variables.get("_memory_dir")
        if mem_dir:
            env_lines.append(f" - Persistent memory directory: {mem_dir} (already exists and is writable; index at {pathlib.Path(mem_dir) / 'MEMORY.md'})")
        sections.append({"name": "env", "text": "\n".join(env_lines)})
        if self.active_model_spec:
            sections.append({"name": "active_model", "text": f"You are powered by the model {self.active_model_spec}."})
        deferred = self.variables.get("_deferred_tools")
        if deferred:
            dlist = "\n".join(deferred)
            sections.append(
                {
                    "name": "deferred_tools",
                    "text": (
                        "The following deferred tools are now available via tool_search. "
                        'Their schemas are NOT loaded; calling them directly will fail. Use tool_search with query "select:<name>[,<name>...]" to load tool schemas before calling them:\n'
                        + dlist
                    ),
                }
            )
        sections.append({"name": "current_date", "text": f"Today's date is {date.today().isoformat()}."})
        if self.permission_policy is not None:
            sections.append({"name": "permission_policy", "text": self.permission_policy.context_note()})
        if recalled_context:
            sections.append({"name": "skills", "text": recalled_context})
        return sections

    def build_model_messages(self, recalled_context: str = "") -> list[Message]:
        """Keep Role.SYSTEM static for KV-cache stability; emit `<system-reminder>` runtime-context snapshot."""
        out: list[Message] = []
        if self.instructions:
            out.append(Message(role=Role.SYSTEM, content=self.instructions))
        sections = self.build_runtime_context_sections(recalled_context)
        if sections:
            body = "\n\n".join(s["text"] for s in sections)
            out.append(
                Message(
                    role=Role.USER,
                    content=f"<system-reminder>\nCurrent runtime context:\n{body}\n</system-reminder>",
                )
            )
        out.extend(self.messages)
        return out

    async def emit(
        self,
        event_type: str,
        data: dict[str, Any] | None = None,
        *,
        durable: bool = False,
    ) -> StreamEvent:
        ev = StreamEvent(
            type=event_type,
            run_id=self.run_id,
            agent_id=self.agent_id,
            session_id=self.session_id,
            data=data or {},
            durable=durable,
        )
        return await self.event_bus.emit(ev)
