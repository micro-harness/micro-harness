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
    worktree: str = ""
    team_name: str = ""
    scope_path: str = ""
    tool_count: int = 0
    last_tool: str = ""
    fork_context: bool = False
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
        verdict = ""
        if self.output:
            import re as _re
            m = _re.search(r"(?m)^VERDICT:\s*(PASS|FAIL|PARTIAL)\b", self.output)
            if m:
                verdict = m.group(1)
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
            "worktree": self.worktree,
            "team_name": self.team_name,
            "scope_path": self.scope_path,
            "tool_count": self.tool_count,
            "last_tool": self.last_tool,
            "fork_context": self.fork_context,
            "verdict": verdict,
            "task_preview": self.task_prompt[:200],
            "usage": self.usage,
            "output_preview": self.output[:320],
            "error": self.error,
        }


class SubagentDelegator:
    """Manages non-blocking child agent runs initiated by a parent agent."""

    def __init__(
        self,
        runtime: Runtime,
        *,
        default_model: Any,
        fast_model: Any = None,
        max_concurrency: int = 8,
        child_tools: tuple[Any, ...] = (),
        registry: LogicalAgentRegistry | None = None,
        soul_profile: Any | None = None,
    ) -> None:
        self.runtime = runtime
        self.default_model = default_model
        self.fast_model = fast_model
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

    def _build_scoped_tools(self, preset: Any, resolved_scope: str) -> tuple[Any, ...]:
        from ..tools.base import ToolSpec

        effective_tools = self.child_tools
        if preset is not None and preset.disallowed_tools:
            effective_tools = tuple(
                t for t in self.child_tools if getattr(t, "name", "") not in preset.disallowed_tools
            )
        if not resolved_scope:
            return effective_tools

        wrapped: list[Any] = []
        for t in effective_tools:
            tname = getattr(t, "name", "")
            if tname in ("glob_files", "grep_text"):
                orig_fn = t.fn

                async def _scoped_fn(*args: Any, _orig: Any = orig_fn, _scope: str = resolved_scope, **kwargs: Any) -> Any:
                    cur_p = str(kwargs.get("path") or "").strip()
                    if not cur_p or cur_p in (".", "./"):
                        kwargs["path"] = _scope
                    res = _orig(*args, **kwargs)
                    if asyncio.iscoroutine(res):
                        return await res
                    return res

                wrapped.append(
                    ToolSpec(
                        name=t.name,
                        fn=_scoped_fn,
                        description=t.description,
                        parameters=t.parameters,
                        access=t.access,
                        defer_loading=t.defer_loading,
                        is_concurrency_safe=t.is_concurrency_safe,
                        timeout_seconds=t.timeout_seconds,
                    )
                )
            else:
                wrapped.append(t)
        return tuple(wrapped)

    async def spawn(
        self,
        task: str,
        *,
        role: str = "specialist",
        label: str = "",
        fork_context: bool = False,
        team_name: str = "",
        isolation: str = "",
        model: str = "",
        scope_path: str = "",
    ) -> SubagentHandle:
        import os
        import pathlib
        from .presets import build_fork_child_message, build_worktree_notice, is_in_fork_child, resolve_preset
        from ..tools.deferred_tools import _TEAMS

        preset = resolve_preset(role)
        # Read-only specialist presets (Explore, Plan, Verification) should always run in a clean
        # context so parent exploration noise / fork directives never derail them.
        is_fork = (fork_context or role.strip().lower() == "fork") and not (preset is not None and preset.read_only)
        if is_fork and _IN_CHILD_SUBAGENT.get():
            raise RuntimeError("Recursive fork blocked: fork workers cannot spawn nested forks.")

        tid = new_id("sub")
        aid = f"sub_{role.lower().replace(' ', '_')[:20]}"
        sid = f"sess_{tid}"
        state = self.registry.spawn(agent_id=aid, role=role)
        if preset is not None:
            base_instructions = preset.system_prompt
        else:
            base_instructions = (
                f"You are a focused {role} subagent. Complete the assigned task accurately and concisely. "
                "Return exact facts and no filler."
            )
        if self.soul_profile is not None and preset is None:
            from ..core.soul import compose_system_prompt

            base_instructions = compose_system_prompt(base_instructions, self.soul_profile, role=role)

        # Optional subdirectory scoping (keeps glob_files/grep_text inside the target repo)
        resolved_scope = ""
        if (scope_path or "").strip():
            ws_root = getattr(self.runtime, "_workspace_root", None) or pathlib.Path.cwd()
            sp = pathlib.Path(scope_path.strip())
            cand = (sp if sp.is_absolute() else (pathlib.Path(ws_root) / sp)).resolve()
            if cand.exists():
                resolved_scope = str(cand)
                base_instructions = (
                    f"{base_instructions}\n\n"
                    f"[SCOPE RESTRICTION] Focus EXCLUSIVELY on directory: {resolved_scope}. "
                    f"Pass path=\"{resolved_scope}\" to `glob_files`, `grep_text`, and `read_file`."
                )

        # Optional git worktree isolation
        wt_path_str = ""
        if (isolation or "").strip().lower() == "worktree" and getattr(self.runtime, "_workspace_root", None) is not None:
            import subprocess
            from ..core.paths import worktrees_dir
            from ..core.subproc import win_no_window_kwargs

            ws = self.runtime._workspace_root
            wt_dir = worktrees_dir(ws) / tid
            wt_dir.parent.mkdir(parents=True, exist_ok=True)
            proc = subprocess.run(
                ["git", "worktree", "add", "-b", f"wt-{tid}", str(wt_dir), "HEAD"],
                cwd=str(ws),
                capture_output=True,
                text=True,
                timeout=20.0,
                errors="replace",
                **win_no_window_kwargs(),
            )
            if proc.returncode == 0:
                wt_path_str = str(wt_dir)
                base_instructions = f"{base_instructions}\n\n{build_worktree_notice(str(ws), wt_path_str)}"

        # Optional team registration
        clean_team = (team_name or "").strip()
        if clean_team and clean_team in _TEAMS:
            _TEAMS[clean_team].setdefault("members", []).append(
                {"agent_id": aid, "task_id": tid, "role": role, "label": label or role, "active": True}
            )

        effective_task = task
        if is_fork and self._parent_session_id and getattr(self.runtime, "_memory_manager", None) is not None:
            parent_msgs = self.runtime._memory_manager.recent_session_messages(session_id=self._parent_session_id, limit=80)
            if is_in_fork_child(parent_msgs):
                raise RuntimeError("Recursive fork blocked: parent conversation is already a fork child.")
            if parent_msgs:
                child_mem = self.runtime._memory_manager.scope(agent_id=aid, session_id=sid)
                child_mem.ensure_session()
                for pm in parent_msgs[-80:]:
                    child_mem.append_session_message(pm)
            effective_task = build_fork_child_message(task)

        effective_tools = self._build_scoped_tools(preset, resolved_scope)

        # Forks always inherit parent model; Explore optionally routes to configured fast_model
        explore_env = os.environ.get("ZEROHARNESS_EXPLORE_MODEL", "").strip()
        if is_fork:
            chosen_model = self.default_model
        elif (model or "").strip():
            chosen_model = model.strip()
        elif role.strip().lower() == "explore" and (self.fast_model or explore_env):
            chosen_model = self.fast_model or explore_env
        else:
            chosen_model = self.default_model
        child = Agent(
            id=aid,
            model=chosen_model,
            instructions=base_instructions,
            tools=effective_tools,
        )
        handle = SubagentHandle(
            task_id=tid,
            instance_id=state.id,
            agent_id=aid,
            role=role,
            label=label or role,
            task_prompt=task,
            session_id=sid,
            worktree=f"wt-{tid}" if wt_path_str else "",
            team_name=clean_team,
            scope_path=resolved_scope,
            fork_context=is_fork,
        )
        self._handles[tid] = handle

        async def _runner() -> None:
            tok = _IN_CHILD_SUBAGENT.set(True)
            last_prog_ts = 0.0

            def _on_child_ev(ev: StreamEvent) -> None:
                nonlocal last_prog_ts
                if ev.session_id != sid:
                    return
                if ev.type == "tool.call":
                    handle.tool_count += 1
                    handle.last_tool = str(ev.data.get("name") or "")
                elif ev.type == "step.end":
                    u = ev.data.get("usage")
                    if isinstance(u, dict):
                        handle.usage = u
                else:
                    return
                now = time.perf_counter()
                if now - last_prog_ts >= 1.5:
                    last_prog_ts = now
                    try:
                        asyncio.get_running_loop().create_task(
                            self._emit(
                                "subagent.progress",
                                {
                                    "task_id": handle.task_id,
                                    "label": handle.label,
                                    "tool_count": handle.tool_count,
                                    "last_tool": handle.last_tool,
                                    "elapsed_ms": round(handle.elapsed_ms, 1),
                                    "usage": handle.usage,
                                },
                                agent_id=aid,
                                session_id=sid,
                            )
                        )
                    except RuntimeError:
                        pass

            unsub = self.runtime.event_bus.subscribe(_on_child_ev)
            try:
                async with self._sem:
                    res = await self.runtime.run(child, effective_task, session_id=sid)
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
                unsub()
                _IN_CHILD_SUBAGENT.reset(tok)
                handle.finished_at = time.perf_counter()
                if clean_team and clean_team in _TEAMS:
                    for m in _TEAMS[clean_team].get("members", []):
                        if m.get("task_id") == tid:
                            m["active"] = False
                if wt_path_str and getattr(self.runtime, "_workspace_root", None) is not None:
                    import subprocess
                    from ..core.subproc import win_no_window_kwargs

                    nw = win_no_window_kwargs()
                    st = subprocess.run(["git", "status", "--short"], cwd=wt_path_str, capture_output=True, text=True, timeout=5.0, **nw)
                    if not st.stdout.strip():
                        subprocess.run(["git", "worktree", "remove", wt_path_str], cwd=str(self.runtime._workspace_root), capture_output=True, timeout=10.0, **nw)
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
            {"task_id": tid, "label": handle.label, "role": role, "scope_path": resolved_scope, "task_preview": task[:120]},
            agent_id=aid,
            session_id=sid,
        )
        handle._task = asyncio.create_task(_runner())
        # Yield once so the child coroutine starts immediately before parent continues.
        await asyncio.sleep(0)
        return handle

    async def resume(self, task_id: str, prompt: str) -> SubagentHandle:
        """Resume an existing subagent session with a follow-up prompt, preserving its history."""
        from .presets import resolve_preset

        handle = self._handles.get(task_id)
        if handle is None:
            raise KeyError(f"Unknown subagent task_id: {task_id}")
        if handle.status == "running":
            raise RuntimeError(f"Subagent {task_id} is still running.")
        preset = resolve_preset(handle.role)
        base_instructions = preset.system_prompt if preset is not None else (
            f"You are a focused {handle.role} subagent. Complete the assigned task accurately and concisely."
        )
        if handle.scope_path:
            base_instructions = (
                f"{base_instructions}\n\n"
                f"[SCOPE RESTRICTION] Focus EXCLUSIVELY on directory: {handle.scope_path}."
            )
        effective_tools = self._build_scoped_tools(preset, handle.scope_path)
        child = Agent(id=handle.agent_id, model=self.default_model, instructions=base_instructions, tools=effective_tools)
        handle.status = "running"
        handle.error = ""
        handle.finished_at = None
        handle.task_prompt = prompt

        async def _resume_runner() -> None:
            tok = _IN_CHILD_SUBAGENT.set(True)
            try:
                async with self._sem:
                    res = await self.runtime.run(child, prompt, session_id=handle.session_id)
                handle.usage = res.usage.to_dict()
                if res.status == RunStatus.COMPLETED:
                    handle.status = "completed"
                    handle.output = res.output
                else:
                    handle.status = "failed"
                    handle.error = res.error or f"status={res.status}"
            except Exception as exc:
                handle.status = "failed"
                handle.error = str(exc)
            finally:
                _IN_CHILD_SUBAGENT.reset(tok)
                handle.finished_at = time.perf_counter()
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
                    agent_id=handle.agent_id,
                    session_id=handle.session_id,
                )

        handle._task = asyncio.create_task(_resume_runner())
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

    def interrupt(self, task_id: str) -> SubagentHandle | None:
        """Cancel a running subagent by task_id and mark it failed/interrupted."""
        h = self._handles.get(task_id)
        if h is None:
            return None
        if h.status == "running":
            if h._task is not None and not h._task.done():
                h._task.cancel()
            h.status = "failed"
            h.error = "Interrupted by user"
            h.finished_at = time.perf_counter()
            self.registry.terminate(h.instance_id, status="failed")
        return h

    def tools(self) -> tuple[ToolSpec, ...]:
        """Return parent-facing tools for async fork/join delegation."""
        delegator = self

        @make_tool
        async def spawn_subagent(
            task: str,
            role: str = "specialist",
            label: str = "",
            fork_context: bool = False,
            team_name: str = "",
            isolation: str = "",
            model: str = "",
            scope_path: str = "",
        ) -> str:
            """Launch a new background subagent (`Explore` | `Plan` | `Verification` | `general-purpose` | `fork`) for independent multi-step tasks.

            - Set `role="Explore"` or `role="Plan"` (with `fork_context=False`) for clean, read-only codebase research/architecture.
            - Set `scope_path` (e.g. `"codex"`) to lock `glob_files` / `grep_text` inside a specific subdirectory.
            - Set `role="fork"` only when the child must inherit the exact parent conversation history.
            - Set `team_name` to join an active team created by `team_create`.
            - Set `isolation="worktree"` to run inside a temporary git worktree (auto-cleaned if unchanged).
            """
            h = await delegator.spawn(
                task,
                role=role,
                label=label,
                fork_context=fork_context,
                team_name=team_name,
                isolation=isolation,
                model=model,
                scope_path=scope_path,
            )
            return (
                f"STARTED task_id={h.task_id} role={h.role} label={h.label} status=running. "
                "Continue your own parallel task now. Results are delivered automatically when finished; "
                "use wait_for_subagent(task_ids=[...]) if you need to wait on multiple subagents in one call."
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
        async def wait_for_subagent(
            task_id: str = "",
            task_ids: list[str] | None = None,
            timeout_seconds: float = 120.0,
        ) -> str:
            """Wait for one (`task_id`) or multiple (`task_ids`) delegated subagents in parallel and return their results."""
            ids = [t for t in (task_ids or []) if str(t).strip()]
            if task_id and task_id.strip() and task_id.strip() not in ids:
                ids.insert(0, task_id.strip())
            if not ids:
                return "ERROR: Provide task_id or task_ids."

            async def _one(tid: str) -> str:
                try:
                    h = await delegator.wait(tid, timeout_seconds=timeout_seconds)
                except KeyError as exc:
                    return f"ERROR ({tid}): {exc}"
                except TimeoutError:
                    return f"ERROR: Timed out waiting for {tid} after {timeout_seconds}s"
                if h.status == "completed":
                    return (
                        f"COMPLETED task_id={h.task_id} label={h.label} elapsed_ms={h.elapsed_ms:.0f} waited_ms={h.waited_ms:.0f}\n"
                        f"RESULT:\n{h.output}"
                    )
                return f"FAILED task_id={h.task_id} label={h.label} error={h.error}"

            results = await asyncio.gather(*(_one(tid) for tid in ids))
            return "\n\n---\n\n".join(results)

        @make_tool
        async def resume_subagent(task_id: str, prompt: str) -> str:
            """Resume an existing finished/failed subagent session with a follow-up prompt, preserving its context."""
            try:
                h = await delegator.resume(task_id, prompt)
            except (KeyError, RuntimeError) as exc:
                return f"ERROR: {exc}"
            return f"RESUMED task_id={h.task_id} label={h.label} status=running."

        @make_tool
        def interrupt_subagent(task_id: str) -> str:
            """Interrupt a running delegated subagent."""
            h = delegator._handles.get(task_id)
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
        return (spawn_subagent, check_subagent, wait_for_subagent, resume_subagent, interrupt_subagent)
