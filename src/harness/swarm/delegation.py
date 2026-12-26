# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/swarm/delegation.py - Non-blocking async fork/join subagent delegation tools.

"""Non-blocking async fork/join subagent delegation tools.

Allows a parent agent to:
1. Spawn a real background subagent (`spawn_subagent`) and get a `task_id` immediately.
2. Keep working on its own task concurrently while the subagent runs.
3. Check status non-blockingly (`check_subagent`).
4. Wait for the subagent to complete (`wait_for_subagent`) and synthesize dependent outputs.

Zero external dependencies. Bounded by an `asyncio.Semaphore` and tracked in
`LogicalAgentRegistry`.
"""

from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass, field
import time
from typing import Any

from ..core.agent import Agent
from ..core.runtime import Runtime
from ..core.types import Message, Role, RunStatus, StreamEvent, new_id
from ..tools.base import ToolSpec, tool as make_tool
from .registry import LogicalAgentRegistry

# Marks coroutines running inside a delegated child so pre-step steering only
# injects completed results into the parent (never into sibling children).
_IN_CHILD_SUBAGENT: ContextVar[bool] = ContextVar("_micro_harness_in_child", default=False)

BUILTIN_AGENT_PRESETS: dict[str, str] = {
    "explore": "Read-only codebase exploration specialist: find files, search symbols, and report exact paths and line ranges.",
    "plan": "Software architect specialist: design concise implementation plans with exact file targets and tradeoffs.",
    "verification": "Verification specialist: run tests/checks on completed work and report exact pass/fail evidence.",
    "general": "General-purpose subagent for isolated multi-step tasks.",
}


@dataclass(slots=True)
class SubagentHandle:
    task_id: str
    instance_id: str
    agent_id: str
    role: str
    label: str
    task_prompt: str
    session_id: str
    status: str = "running"
    output: str = ""
    error: str = ""
    spawned_at: float = field(default_factory=time.perf_counter)
    finished_at: float | None = None
    wait_started_at: float | None = None
    wait_finished_at: float | None = None
    usage: dict[str, Any] = field(default_factory=dict)
    _task: asyncio.Task[None] | None = None

    @property
    def elapsed_ms(self) -> float:
        end = self.finished_at if self.finished_at is not None else time.perf_counter()
        return max(0.0, (end - self.spawned_at) * 1000.0)

    @property
    def waited_ms(self) -> float:
        if self.wait_started_at is None or self.wait_finished_at is None:
            return 0.0
        return max(0.0, (self.wait_finished_at - self.wait_started_at) * 1000.0)

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "instance_id": self.instance_id,
            "agent_id": self.agent_id,
            "role": self.role,
            "label": self.label,
            "status": self.status,
            "elapsed_ms": round(self.elapsed_ms, 1),
            "waited_ms": round(self.waited_ms, 1),
            "session_id": self.session_id,
            "usage": self.usage,
            "output_preview": self.output[:240],
            "error": self.error,
        }


class SubagentDelegator:
    """Manages non-blocking child agent runs initiated by a parent agent."""

    def __init__(
        self,
        runtime: Runtime,
        *,
        default_model: Any,
        max_concurrency: int = 8,
        child_tools: tuple[Any, ...] = (),
        registry: LogicalAgentRegistry | None = None,
        soul_profile: Any | None = None,
    ) -> None:
        self.runtime = runtime
        self.default_model = default_model
        self.child_tools = child_tools
        self.soul_profile = soul_profile
        self.registry = registry or LogicalAgentRegistry(max_agents=1_000, recent_cap=200)
        self._sem = asyncio.Semaphore(max(1, max_concurrency))
        self._handles: dict[str, SubagentHandle] = {}
        self._pending_completions: deque[SubagentHandle] = deque()
        self._delivered_ids: set[str] = set()
        self._parent_session_id: str | None = None

    def attach(self, runtime: Runtime, *, parent_session_id: str | None = None) -> Callable[[], None]:
        """Hook `agent/pre-step` so finished subagent results automatically steer the parent.

        - Mid-run: if a child finishes while the parent is still executing, the
          result is injected on the parent's very next LLM step without polling.
        - Post-turn: if a child finishes after the parent's turn ended, the result
          remains queued and is automatically injected on the parent's next turn.
        """
        if parent_session_id is not None:
            self._parent_session_id = parent_session_id

        async def _steer_pre_step(messages: list[Message], nxt: Callable[[list[Message]], Any]) -> list[Message]:
            if _IN_CHILD_SUBAGENT.get() or not self._pending_completions:
                return await nxt(messages)
            completed = self.drain_completed()
            if completed:
                blocks = [self._format_completion(h) for h in completed]
                framed = "\n\n".join(blocks)
                messages = [*messages, Message(role=Role.USER, content=framed)]
                await runtime.event_bus.emit(
                    StreamEvent(
                        type="context.injection",
                        run_id="subagent-steering",
                        agent_id="delegator",
                        session_id=self._parent_session_id or "",
                        data={
                            "source": "subagent-result",
                            "form": "steering",
                            "task_ids": [h.task_id for h in completed],
                            "labels": [h.label for h in completed],
                            "count": len(completed),
                        },
                        durable=True,
                    )
                )
            return await nxt(messages)

        return runtime.plugins.hook("agent/pre-step", _steer_pre_step)

    @staticmethod
    def _format_completion(h: SubagentHandle) -> str:
        if h.status == "completed":
            return (
                f'<subagent_completion task_id="{h.task_id}" role="{h.role}" '
                f'label="{h.label}" status="completed" elapsed_ms="{h.elapsed_ms:.0f}">\n'
                f"{h.output}\n"
                "</subagent_completion>"
            )
        return (
            f'<subagent_completion task_id="{h.task_id}" role="{h.role}" '
            f'label="{h.label}" status="failed" elapsed_ms="{h.elapsed_ms:.0f}">\n'
            f"ERROR: {h.error}\n"
            "</subagent_completion>"
        )

    def drain_completed(self) -> list[SubagentHandle]:
        """Pop all finished, not-yet-delivered subagent handles."""
        out: list[SubagentHandle] = []
        while self._pending_completions:
            h = self._pending_completions.popleft()
            if h.task_id in self._delivered_ids:
                continue
            self._delivered_ids.add(h.task_id)
            out.append(h)
        return out

    def _mark_delivered(self, task_id: str) -> None:
        self._delivered_ids.add(task_id)

    @property
    def handles(self) -> dict[str, SubagentHandle]:
        return dict(self._handles)

    async def _emit(self, ev_type: str, data: dict[str, Any], *, agent_id: str, session_id: str) -> None:
        await self.runtime.event_bus.emit(
            StreamEvent(
                type=ev_type,
                run_id=data.get("task_id", "subagent"),
                agent_id=agent_id,
                session_id=session_id,
                data=data,
                durable=True,
            )
        )

    async def spawn(
        self,
        task: str,
        *,
        role: str = "specialist",
        label: str = "",
        fork_context: bool = False,
    ) -> SubagentHandle:
        tid = new_id("sub")
        aid = f"sub_{role.lower().replace(' ', '_')[:20]}"
        sid = f"sess_{tid}"
        state = self.registry.spawn(agent_id=aid, role=role)
        base_instructions = (
            f"You are a focused {role} subagent. Complete the assigned task accurately and concisely. "
            "Return exact facts and no filler, no emojis, no em dashes."
        )
        if self.soul_profile is not None:
            from ..core.soul import compose_system_prompt

            base_instructions = compose_system_prompt(base_instructions, self.soul_profile, role=role)
        if fork_context and self._parent_session_id and getattr(self.runtime, "_memory_manager", None) is not None:
            parent_msgs = self.runtime._memory_manager.recent_session_messages(session_id=self._parent_session_id, limit=16)
            if parent_msgs:
                child_mem = self.runtime._memory_manager.scope(agent_id=aid, session_id=sid)
                child_mem.ensure_session()
                for pm in parent_msgs[-16:]:
                    child_mem.append_session_message(pm)
        child = Agent(
            id=aid,
            model=self.default_model,
            instructions=base_instructions,
            tools=self.child_tools,
        )
        handle = SubagentHandle(
            task_id=tid,
            instance_id=state.id,
            agent_id=aid,
            role=role,
            label=label or role,
            task_prompt=task,
            session_id=sid,
        )
        self._handles[tid] = handle

        async def _runner() -> None:
            tok = _IN_CHILD_SUBAGENT.set(True)
            try:
                async with self._sem:
                    res = await self.runtime.run(child, task, session_id=sid)
                handle.usage = res.usage.to_dict()
                if res.status == RunStatus.COMPLETED:
                    handle.status = "completed"
                    handle.output = res.output
                    self.registry.terminate(state.id, status="completed")
                else:
                    handle.status = "failed"
                    handle.error = res.error or f"status={res.status}"
                    self.registry.terminate(state.id, status="failed")
            except Exception as exc:
                handle.status = "failed"
                handle.error = str(exc)
                self.registry.terminate(state.id, status="failed")
            finally:
                _IN_CHILD_SUBAGENT.reset(tok)
                handle.finished_at = time.perf_counter()
                if handle.task_id not in self._delivered_ids:
                    self._pending_completions.append(handle)
                await self._emit(
                    "subagent.completed",
                    {
                        "task_id": handle.task_id,
                        "label": handle.label,
                        "status": handle.status,
                        "elapsed_ms": round(handle.elapsed_ms, 1),
                        "usage": handle.usage,
                    },
                    agent_id=aid,
                    session_id=sid,
                )

        await self._emit(
            "subagent.spawned",
            {"task_id": tid, "label": handle.label, "role": role, "task_preview": task[:120]},
            agent_id=aid,
            session_id=sid,
        )
        handle._task = asyncio.create_task(_runner())
        # Yield once so the child coroutine starts immediately before parent continues.
        await asyncio.sleep(0)
        return handle

    async def wait(self, task_id: str, *, timeout_seconds: float = 120.0) -> SubagentHandle:
        handle = self._handles.get(task_id)
        if handle is None:
            raise KeyError(f"Unknown subagent task_id: {task_id}")
        handle.wait_started_at = time.perf_counter()
        if handle._task is not None and not handle._task.done():
            await asyncio.wait_for(asyncio.shield(handle._task), timeout=timeout_seconds)
        handle.wait_finished_at = time.perf_counter()
        self._mark_delivered(handle.task_id)
        await self._emit(
            "subagent.waited",
            {
                "task_id": handle.task_id,
                "status": handle.status,
                "waited_ms": round(handle.waited_ms, 1),
                "total_elapsed_ms": round(handle.elapsed_ms, 1),
            },
            agent_id=handle.agent_id,
            session_id=handle.session_id,
        )
        return handle

    def tools(self) -> tuple[ToolSpec, ...]:
        """Return parent-facing tools for async fork/join delegation."""
        delegator = self

        @make_tool
        async def spawn_subagent(
            task: str,
            role: str = "specialist",
            label: str = "",
            fork_context: bool = False,
        ) -> str:
            """Launch a new background subagent to handle complex, independent multi-step tasks.

            Reach for this when you have independent work to run in parallel or when answering would mean reading across several files.
            Do the work yourself when it is a handful of tool calls or a lookup whose target you already know; when in doubt, don't spawn.
            Brief it like a peer: state the goal, what you ruled out, and point at exact files. Set `fork_context=True` to inherit your conversation context.
            Subagents run in the background; continue your own parallel work and use `wait_for_subagent` only when ready to combine results.
            """
            h = await delegator.spawn(task, role=role, label=label, fork_context=fork_context)
            return (
                f"STARTED task_id={h.task_id} role={h.role} label={h.label} status=running. "
                "Continue your own parallel task now, then call wait_for_subagent(task_id) when ready to combine results."
            )

        @make_tool
        def check_subagent(task_id: str) -> str:
            """Check a delegated subagent's status without blocking."""
            h = delegator._handles.get(task_id)
            if h is None:
                return f"ERROR: Unknown task_id={task_id}"
            if h.status == "running":
                return f"task_id={h.task_id} status=running elapsed_ms={h.elapsed_ms:.0f}"
            if h.status == "completed":
                delegator._mark_delivered(h.task_id)
                return f"task_id={h.task_id} status=completed elapsed_ms={h.elapsed_ms:.0f}\nRESULT:\n{h.output}"
            delegator._mark_delivered(h.task_id)
            return f"task_id={h.task_id} status=failed error={h.error}"

        @make_tool
        async def wait_for_subagent(task_id: str, timeout_seconds: float = 120.0) -> str:
            """Wait for a delegated subagent to finish and return its full result."""
            try:
                h = await delegator.wait(task_id, timeout_seconds=timeout_seconds)
            except KeyError as exc:
                return f"ERROR: {exc}"
            except TimeoutError:
                return f"ERROR: Timed out waiting for {task_id} after {timeout_seconds}s"
            if h.status == "completed":
                return (
                    f"COMPLETED task_id={h.task_id} elapsed_ms={h.elapsed_ms:.0f} waited_ms={h.waited_ms:.0f}\n"
                    f"RESULT:\n{h.output}"
                )
            return f"FAILED task_id={h.task_id} error={h.error}"

        @make_tool
        def interrupt_subagent(task_id: str) -> str:
            """Interrupt a running delegated subagent."""
            h = delegator.handles.get(task_id)
            if h is None:
                return f"ERROR: Unknown task_id={task_id}"
            if h.status != "running":
                return f"task_id={task_id} already {h.status}"
            if h._task is not None and not h._task.done():
                h._task.cancel()
            h.status = "failed"
            h.error = "interrupted"
            h.finished_at = time.perf_counter()
            return f"interrupted task_id={task_id}"

        wait_for_subagent.timeout_seconds = 600.0  # type: ignore[attr-defined]
        return (spawn_subagent, check_subagent, wait_for_subagent, interrupt_subagent)
