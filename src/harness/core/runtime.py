# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/core/runtime.py - Universal Agent Runtime kernel.

"""Universal Agent Runtime kernel."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
import pathlib
from typing import Any

from .agent import Agent
from .context import ExecutionContext
from .events import EventBus
from .plugins import Disposer, PluginHost
from .types import Message, Role, RunResult, RunStatus, StreamEvent, new_id


class Runtime:
    """Central execution kernel decoupling agent definition, runtime, and memory."""

    def __init__(
        self,
        *,
        storage: str | pathlib.Path | None = None,
        spill_dir: str | pathlib.Path | None = None,
        spill_threshold_bytes: int = 100_000,
        max_event_history: int = 512,
        permission_mode: str = "workspace-write",
        workspace_root: str | pathlib.Path | None = None,
        time_context: bool = False,
        time_zone: str | None = None,
        time_refresh_interval_ms: int = 600_000,
        agent_instructions: bool = False,
        agent_instructions_max_bytes: int = 65_536,
        enable_todo: bool = True,
        enable_coding_tools: bool = True,
        enable_web_tools: bool = True,
        enable_goal_tools: bool = False,
        enable_delegation: bool = True,
        enable_extensions: bool = False,
        enable_hot_reload: bool = False,
        enable_genui: bool = False,
        enable_automations: bool = False,
        repeat_guard: bool = False,
        repeat_guard_thresholds: tuple[int, ...] = (3, 5, 8),
        mirage_enabled: bool = False,
        mirage_processor: Any | None = None,
    ) -> None:
        from .permissions import PermissionPolicy, parse_permission_mode

        self.plugins = PluginHost()
        self.event_bus = EventBus(max_history=max_event_history)
        self._active_cancels: dict[str, asyncio.Event] = {}
        self._active_session_runs: dict[str, str] = {}
        self._active_steer_events: dict[str, asyncio.Event] = {}
        self._architectures: dict[str, Any] = {}
        self._agents: dict[str, Agent] = {}
        self._session_agents: dict[str, Agent] = {}
        self._wakeup_tasks: set[asyncio.Task[Any]] = set()
        self._triggers: dict[str, list[tuple[Agent, Any]]] = {}
        self._default_permission_mode = parse_permission_mode(permission_mode)
        self._workspace_root = pathlib.Path(workspace_root).resolve() if workspace_root else pathlib.Path.cwd().resolve()
        self._session_policies: dict[str, PermissionPolicy] = {}
        self._time_context: Any | None = None
        if time_context:
            self.enable_time_context(time_zone=time_zone, refresh_interval_ms=time_refresh_interval_ms)
        self._agent_instructions: Any | None = None
        if agent_instructions:
            self.enable_agent_instructions(max_bytes=agent_instructions_max_bytes)
        self._todo_store: Any | None = None
        if enable_todo:
            from ..tools.todo import TodoStore

            def _load_persisted_todos(sid: str) -> list[dict[str, Any]]:
                mm = self._memory_manager
                if mm is None or not hasattr(mm, "_conn"):
                    return []
                row = mm._conn.execute(
                    "SELECT data_json FROM events WHERE session_id = ? AND type = 'todo.updated' ORDER BY id DESC LIMIT 1",
                    (sid,),
                ).fetchone()
                if not row or not row[0]:
                    return []
                import json as _json
                data = _json.loads(row[0])
                raw = data.get("todos") if isinstance(data, dict) else None
                return raw if isinstance(raw, list) else []

            self._todo_store = TodoStore(allow_parallel_in_progress=True, loader=_load_persisted_todos)
        self._enable_coding_tools = enable_coding_tools
        self._enable_web_tools = enable_web_tools
        self._goal_store: Any | None = None
        if enable_goal_tools:
            from .goals import GoalStore

            self._goal_store = GoalStore()
        self._enable_delegation = enable_delegation
        self._enable_extensions = enable_extensions
        self._enable_hot_reload = enable_hot_reload
        self._enable_genui = enable_genui
        self._enable_automations = enable_automations
        self._automations: Any | None = None
        self._delegators: dict[str, Any] = {}
        self._extensions: Any | None = None
        self._hot_reloader: Any | None = None
        self._custom_tools: dict[str, Any] = {}
        self._custom_routes: dict[tuple[str, str], Any] = {}
        self._repeat_guard: Any | None = None
        if repeat_guard:
            from .guards import RepeatToolGuard

            self._repeat_guard = RepeatToolGuard(thresholds=repeat_guard_thresholds)
        from .jobs import JobManager

        self.jobs = JobManager(self.event_bus)
        from .file_history import FileHistoryStore

        self._file_history = FileHistoryStore()
        self._storage_path = pathlib.Path(storage) if storage else None
        self._mirage_enabled = mirage_enabled
        self._mirage_processor = mirage_processor
        self._mirage: Any | None = None
        self._memory_manager: Any | None = None
        self._spill_dir = pathlib.Path(spill_dir) if spill_dir else (
            self._storage_path / "spill" if self._storage_path else None
        )
        self._spill_threshold = spill_threshold_bytes
        self._spill_store: Any | None = None

        if self._storage_path is not None:
            self._storage_path.mkdir(parents=True, exist_ok=True)
            from ..memory.manager import MemoryManager

            self._memory_manager = MemoryManager(self._storage_path / "memory.db")
            self.event_bus.set_durable_sink(self._persist_event)

    @property
    def memory(self) -> Any | None:
        return self._memory_manager

    @property
    def extensions(self) -> Any:
        if self._extensions is None:
            from .extensions import ExtensionManager

            self._extensions = ExtensionManager(self._storage_path)
        return self._extensions

    def register_tool(self, spec: Any) -> Any:
        """Register a live custom tool callable across runs; returns a disposer."""
        from ..tools.base import ToolSpec, tool as make_tool

        ts = spec if isinstance(spec, ToolSpec) else make_tool(spec)
        self._custom_tools[ts.name] = ts

        def _dispose() -> None:
            if self._custom_tools.get(ts.name) is ts:
                self._custom_tools.pop(ts.name, None)

        return _dispose

    def register_route(self, method: str, path: str, handler: Any) -> Any:
        """Register a live HTTP route `(method, path) -> handler(payload, query)`; returns a disposer."""
        key = (method.upper(), path)
        self._custom_routes[key] = handler

        def _dispose() -> None:
            if self._custom_routes.get(key) is handler:
                self._custom_routes.pop(key, None)

        return _dispose

    @property
    def hot_reloader(self) -> Any:
        if self._hot_reloader is None:
            from .hot_reload import HotReloader

            plugins_dir = (self._storage_path / "hot_plugins") if self._storage_path else None
            self._hot_reloader = HotReloader(plugins_dir=plugins_dir, watch_dirs=(self._workspace_root,))
        return self._hot_reloader

    @property
    def automations(self) -> Any:
        if self._automations is None:
            from .automations import AutomationManager

            self._automations = AutomationManager(self._storage_path, event_bus=self.event_bus)
        return self._automations

    @property
    def mirage(self) -> Any:
        if self._mirage is None:
            from ..perception.mirage import MiragePipeline

            db_path = (self._storage_path / "mirage.db") if self._storage_path else ":memory:"
            self._mirage = MiragePipeline(
                db_path=db_path,
                enabled=self._mirage_enabled,
                processor=self._mirage_processor,
            )
        return self._mirage

    @property
    def cache_tracker(self) -> Any:
        if getattr(self, "_cache_tracker", None) is None:
            from ..context.cache_break import PromptCacheTracker

            self._cache_tracker = PromptCacheTracker()
        return self._cache_tracker

    @property
    def lsp_diagnostics(self) -> Any:
        if getattr(self, "_lsp_diagnostics", None) is None:
            from ..services.lsp_feedback import LSPDiagnosticRegistry

            self._lsp_diagnostics = LSPDiagnosticRegistry()
        return self._lsp_diagnostics

    @property
    def magic_docs(self) -> Any:
        if getattr(self, "_magic_docs", None) is None:
            from ..services.magic_docs import MagicDocsRegistry

            self._magic_docs = MagicDocsRegistry()
        return self._magic_docs

    @property
    def sleep_inhibitor(self) -> Any:
        if getattr(self, "_sleep_inhibitor", None) is None:
            from ..services.os_integration import SleepInhibitor

            self._sleep_inhibitor = SleepInhibitor()
        return self._sleep_inhibitor

    def set_mirage_enabled(self, enabled: bool) -> bool:
        self._mirage_enabled = bool(enabled)
        self.mirage.enabled = self._mirage_enabled
        return self._mirage_enabled

    @property
    def workspace_root(self) -> pathlib.Path:
        return self._workspace_root

    def list_recent_workspaces(self) -> list[str]:
        hist = getattr(self, "_workspace_history", None)
        if not hist:
            return [str(self._workspace_root)]
        return list(hist)

    async def set_workspace_root(self, path: str | pathlib.Path) -> pathlib.Path:
        """Switch the active workspace root live."""
        target = pathlib.Path(str(path).strip()).expanduser().resolve()
        if not target.exists() or not target.is_dir():
            raise ValueError(f"Workspace directory does not exist: {target}")
        prev = str(self._workspace_root)
        self._workspace_root = target
        if not hasattr(self, "_workspace_history"):
            self._workspace_history: list[str] = [prev]
        cur_str = str(target)
        self._workspace_history = [cur_str] + [p for p in self._workspace_history if p != cur_str][:9]
        if self._hot_reloader is not None:
            self._hot_reloader._watch_dirs = (target,)
        await self.event_bus.emit(
            StreamEvent(
                type="workspace.changed",
                run_id="",
                agent_id="",
                session_id="",
                data={"previous": prev, "workspace_root": cur_str},
                durable=True,
            )
        )
        return target

    def set_active_model(self, model_spec: str, *, session_id: str | None = None) -> str:
        """Update the active model spec live (picked up on the very next ReAct step)."""
        spec = str(model_spec).strip()
        if not hasattr(self, "_live_model_override"):
            self._live_model_override: dict[str, str] = {}
        key = session_id or "*"
        self._live_model_override[key] = spec
        return spec

    def get_active_model_override(self, session_id: str) -> str | None:
        overrides = getattr(self, "_live_model_override", None)
        if not overrides:
            return None
        return overrides.get(session_id) or overrides.get("*")

    def inject_skill(self, session_id: str, name: str, content: str) -> dict[str, str]:
        """Queue a mid-turn skill injection consumed at the next ReAct step boundary."""
        if not hasattr(self, "_skill_queues"):
            self._skill_queues: dict[str, list[dict[str, str]]] = {}
        item = {"name": str(name).strip() or "skill", "content": str(content)}
        self._skill_queues.setdefault(session_id, []).append(item)
        return item

    def _drain_skill_queue(self, session_id: str) -> list[dict[str, str]]:
        queues = getattr(self, "_skill_queues", None)
        if not queues:
            return []
        items = queues.pop(session_id, [])
        return items

    def steer_session(self, session_id: str, message: str = "", *, force: bool = True) -> dict[str, Any]:
        """Queue a mid-turn steering message; when `force=True`, interrupt active thinking or tool execution."""
        if not hasattr(self, "_steer_queues"):
            self._steer_queues: dict[str, list[str]] = {}
        active = session_id in getattr(self, "_active_session_runs", {})
        msg = str(message or "").strip()
        if not active:
            return {"ok": True, "active": False, "session_id": session_id, "queued": 0, "forced": False, "messages": []}
        queue = self._steer_queues.setdefault(session_id, [])
        if msg:
            queue.append(msg)
        forced = False
        if force and queue:
            ev = self._active_steer_events.get(session_id)
            if ev is not None:
                ev.set()
                forced = True
        return {
            "ok": True,
            "active": True,
            "session_id": session_id,
            "queued": len(queue),
            "forced": forced,
            "messages": list(queue),
        }

    def cancel_steer(self, session_id: str) -> dict[str, Any]:
        """Cancel all queued steering messages for `session_id` without interrupting the active run."""
        queues = getattr(self, "_steer_queues", None)
        removed = len(queues.pop(session_id, [])) if queues else 0
        ev = self._active_steer_events.get(session_id)
        if ev is not None:
            ev.clear()
        return {"ok": True, "session_id": session_id, "cancelled": removed}

    def _drain_steer_queue(self, session_id: str) -> list[str]:
        queues = getattr(self, "_steer_queues", None)
        if not queues:
            return []
        return queues.pop(session_id, [])

    async def revert_session(self, session_id: str, user_turn_index: int) -> dict[str, Any]:
        """Rewind a session to immediately before the Nth (0-based) user turn."""
        if self._memory_manager is None:
            raise RuntimeError("Memory manager is not enabled on this runtime")
        info = self._memory_manager.revert_to_user_turn(session_id=session_id, user_turn_index=user_turn_index)
        restored_files = self._file_history.restore_from_turn(session_id, user_turn_index)
        info["restored_files"] = restored_files
        await self.event_bus.emit(
            StreamEvent(
                type="session.reverted",
                run_id="",
                agent_id="",
                session_id=session_id,
                data=info,
                durable=True,
            )
        )
        return info

    def set_genui_enabled(self, enabled: bool) -> bool:
        self._enable_genui = bool(enabled)
        return self._enable_genui

    def model_supports_image(self, model_spec: Any) -> bool:
        if not isinstance(model_spec, str):
            return bool(getattr(model_spec, "supports_image", False))
        from ..providers.catalog import get_provider, parse_model_spec

        pid, mid = parse_model_spec(model_spec)
        if pid == "mock":
            return False
        profile = get_provider(pid)
        if profile is not None:
            mspec = profile.models.get(mid)
            if mspec is not None:
                return bool(mspec.supports_image)
        low = mid.lower()
        return any(k in low for k in ("nemotron-3.5-super", "-vl-", "gemini-2.5", "gemini-3", "gpt-4o", "gpt-5", "claude-3", "claude-4"))

    def model_supports_video(self, model_spec: Any) -> bool:
        if not isinstance(model_spec, str):
            return bool(getattr(model_spec, "supports_video", False))
        from ..providers.catalog import get_provider, parse_model_spec

        pid, mid = parse_model_spec(model_spec)
        if pid == "mock":
            return False
        profile = get_provider(pid)
        if profile is not None:
            mspec = profile.models.get(mid)
            if mspec is not None:
                return bool(mspec.supports_video)
        return any(k in mid.lower() for k in ("nemotron-3.5-super", "gemini-2.5", "gemini-3"))

    @property
    def spill(self) -> Any:
        if self._spill_store is None:
            from ..tools.spill import SpillStore

            self._spill_store = SpillStore(
                base_dir=self._spill_dir,
                threshold_bytes=self._spill_threshold,
            )
        return self._spill_store

    def _persist_event(self, ev: StreamEvent) -> None:
        if self._memory_manager is not None:
            self._memory_manager.record_event(ev)

    def register_architecture(self, name: str, architecture: Any) -> Disposer:
        """Register a pluggable Architecture by name; returns a disposer."""
        self._architectures[name] = architecture

        def _dispose() -> None:
            if self._architectures.get(name) is architecture:
                del self._architectures[name]

        return self.plugins.effect(_dispose)

    def attach(self, agent: Agent) -> Agent:
        self._agents[agent.id] = agent
        return agent

    def get_permission_policy(self, session_id: str) -> Any:
        """Resolve effective PermissionPolicy for `session_id` (override -> replay -> default)."""
        from .permissions import PermissionPolicy, parse_permission_mode

        policy = self._session_policies.get(session_id)
        if policy is None:
            mode = self._default_permission_mode
            if self._memory_manager is not None:
                saved = self._memory_manager.last_permission_mode(session_id=session_id)
                if saved:
                    try:
                        mode = parse_permission_mode(saved)
                    except ValueError:
                        pass
            policy = PermissionPolicy(
                mode=mode,
                workspace_root=self._workspace_root,
            )
            self._session_policies[session_id] = policy
        return policy

    def list_sessions(self, *, limit: int = 50) -> list[dict[str, Any]]:
        if self._memory_manager is None:
            return []
        return self._memory_manager.list_sessions(limit=limit)

    def fork_session(self, src_session_id: str, *, new_session_id: str | None = None, up_to_count: int | None = None) -> str:
        if self._memory_manager is None:
            raise RuntimeError("Persistent storage is required to fork sessions.")
        return self._memory_manager.fork_session(
            src_session_id=src_session_id,
            new_session_id=new_session_id,
            up_to_count=up_to_count,
        )

    async def set_permission_mode(self, session_id: str, mode: Any) -> Any:
        """Switch a session's permission mode and emit a durable `permission.mode` event."""
        from .permissions import parse_permission_mode

        resolved = parse_permission_mode(mode)
        policy = self.get_permission_policy(session_id)
        if policy.mode == resolved:
            return policy
        policy.mode = resolved
        await self.event_bus.emit(
            StreamEvent(
                type="permission.mode",
                run_id="",
                agent_id="",
                session_id=session_id,
                data=policy.to_dict(),
                durable=True,
            )
        )
        return policy

    def list_permission_presets(self) -> list[dict[str, str]]:
        from .permissions import PRESET_META, PermissionMode

        return [
            {"id": m.value, **PRESET_META[m]}
            for m in (PermissionMode.READ_ONLY, PermissionMode.WORKSPACE_WRITE, PermissionMode.FULL_ACCESS)
        ]

    def enable_time_context(
        self,
        *,
        time_zone: str | None = None,
        refresh_interval_ms: int = 600_000,
    ) -> Disposer:
        """Enable opt-in `time-context` snapshot injection and `context.injection` events."""
        from .time_context import TimeContextPlugin

        plugin = TimeContextPlugin(time_zone=time_zone, refresh_interval_ms=refresh_interval_ms)
        self._time_context = plugin

        def _dispose() -> None:
            if self._time_context is plugin:
                self._time_context = None

        return self.plugins.effect(_dispose)

    def enable_agent_instructions(self, *, max_bytes: int = 65_536) -> Disposer:
        """Enable `AGENTS.md`/`CLAUDE.md` injection emitting `context.injection` events."""
        from .instructions import AgentInstructionsPlugin

        plugin = AgentInstructionsPlugin(max_bytes=max_bytes)
        self._agent_instructions = plugin

        def _dispose() -> None:
            if self._agent_instructions is plugin:
                self._agent_instructions = None

        return self.plugins.effect(_dispose)

    @property
    def todos(self) -> Any | None:
        return self._todo_store

    def on_event(self, event_name: str, agent: Agent, handler: Any) -> Disposer:
        """Register a proactive trigger handler invoked when `emit_trigger(event_name)` fires."""
        self.attach(agent)
        entry = (agent, handler)
        bucket = self._triggers.setdefault(event_name, [])
        bucket.append(entry)

        def _dispose() -> None:
            try:
                bucket.remove(entry)
            except ValueError:
                pass

        return self.plugins.effect(_dispose)

    async def emit_trigger(self, event_name: str, payload: dict[str, Any] | None = None) -> list[Any]:
        """Dispatch a proactive event to all registered trigger handlers."""
        import inspect

        bucket = self._triggers.get(event_name)
        if not bucket:
            return []
        ev_data = dict(payload or {})
        ev_data.setdefault("event", event_name)
        results: list[Any] = []
        for agent, handler in tuple(bucket):
            res = handler(self, agent, ev_data)
            if inspect.isawaitable(res):
                res = await res
            results.append(res)
        return results

    async def consolidate(
        self,
        agent: Agent,
        *,
        session_id: str,
        provider: Any | None = None,
        limit: int = 40,
    ) -> Any:
        """Consolidate L1 session turns into summary, L2 episodes, and L3 graph facts."""
        if self._memory_manager is None:
            return None
        from ..memory.consolidation import MemoryConsolidator

        scoped = self._memory_manager.scope(agent_id=agent.id, session_id=session_id)
        consolidator = MemoryConsolidator(provider=provider)
        report = await consolidator.consolidate(scoped, limit=limit)
        await self.event_bus.emit(
            StreamEvent(
                type="memory.consolidated",
                run_id="",
                agent_id=agent.id,
                session_id=session_id,
                data={
                    "mode": report.mode,
                    "summary": report.summary,
                    "episodes_added": report.episodes_added,
                    "entities_added": report.entities_added,
                    "relations_added": report.relations_added,
                },
                durable=True,
            )
        )
        return report

    def cancel(self, run_id: str) -> bool:
        ev = self._active_cancels.get(run_id)
        if ev is None:
            return False
        ev.set()
        return True

    def cancel_session(self, session_id: str) -> bool:
        """Cancel the active run (if any) for `session_id`."""
        rid = self._active_session_runs.get(session_id)
        if not rid:
            return False
        from ..tools.interaction import cancel_pending_questions_for_run

        cancel_pending_questions_for_run(rid)
        return self.cancel(rid)

    def _resolve_architecture(self, spec: Any) -> Any:
        if not isinstance(spec, str):
            return spec
        arch = self._architectures.get(spec)
        if arch is not None:
            return arch
        if spec == "react":
            from ..architectures.react import ReActArchitecture

            arch = ReActArchitecture()
            self._architectures["react"] = arch
            return arch
        raise ValueError(f"Unknown architecture: {spec!r}")

    def _resolve_provider(self, spec: Any) -> Any:
        if not isinstance(spec, str):
            return spec
        from ..providers.catalog import resolve_model_provider

        return resolve_model_provider(spec)

    def _build_tool_registry(self, agent: Agent) -> Any:
        from ..tools.registry import ToolRegistry

        reg = ToolRegistry()
        for t in agent.tools:
            reg.register(t)
        return reg

    def get_skill_registry(self) -> Any:
        """Build or return the mtime-cached SkillRegistry across workspace, storage, and enabled plugins."""
        from .paths import skill_search_dirs
        from .skills import SkillRegistry

        skill_entries: list[tuple[pathlib.Path, str]] = []
        builtin_skills = pathlib.Path(__file__).resolve().parent.parent / "builtin_skills"
        if builtin_skills.is_dir():
            skill_entries.append((builtin_skills, ""))
        for plug in self.extensions.plugins.values():
            if plug.enabled and plug.path:
                pp = pathlib.Path(plug.path)
                if pp.is_dir():
                    skill_entries.append((pp, plug.name))
        for d in skill_search_dirs(workspace_root=self._workspace_root, storage_dir=self._storage_path):
            skill_entries.append((d, ""))

        skill_dirs_key = tuple(
            (str(d), plug_name, d.stat().st_mtime_ns if d.exists() else 0)
            for d, plug_name in skill_entries
        )
        cached_skills = getattr(self, "_skill_reg_cache", None)
        if cached_skills is not None and cached_skills[0] == skill_dirs_key:
            return cached_skills[1]
        skill_reg = SkillRegistry()
        for d, plug_name in skill_entries:
            skill_reg.scan(d, plugin=plug_name)
        self._skill_reg_cache = (skill_dirs_key, skill_reg)
        return skill_reg

    async def run(
        self,
        agent: Agent,
        prompt: str,
        *,
        session_id: str | None = None,
        run_id: str | None = None,
        event: dict[str, Any] | None = None,
        client_time_zone: str | None = None,
        images: list[Any] | None = None,
        continue_run: bool = False,
    ) -> RunResult:
        """Execute `agent` on `prompt` and return a structured RunResult."""
        rid = run_id or new_id("run")
        sid = session_id or new_id("sess")
        self._session_agents[sid] = agent
        self.attach(agent)

        cancel_event = asyncio.Event()
        steer_event = asyncio.Event()
        self._active_cancels[rid] = cancel_event
        self._active_session_runs[sid] = rid
        self._active_steer_events[sid] = steer_event

        provider = self._resolve_provider(agent.model)
        arch = self._resolve_architecture(agent.architecture)
        tools = self._build_tool_registry(agent)
        mcp_close: Any | None = None
        mcp_status: list[str] = []
        if self._enable_coding_tools:
            from ..tools.code_mode import make_code_mode_tool
            from ..tools.fs import make_fs_tools
            from ..tools.shell import make_shell_tools

            for fspec in make_fs_tools(self._workspace_root):
                tools.register(fspec)
            for sspec in make_shell_tools(
                self._workspace_root,
                on_job_exit=lambda jid, rc, tail: self.steer(
                    sid,
                    f"<task-notification>\n<task-id>{jid}</task-id>\n"
                    f"<status>{'completed' if rc == 0 else 'failed'}</status>\n"
                    f"<exit-code>{rc}</exit-code>\n"
                    f"<output>{tail[:1500]}</output>\n</task-notification>",
                ),
            ):
                tools.register(sspec)
            tools.register(make_code_mode_tool(self._workspace_root))
        if self._todo_store is not None:
            from ..tools.todo import make_todo_tools

            for tspec in make_todo_tools(
                self._todo_store,
                session_id=sid,
                event_bus=self.event_bus,
                run_id=rid,
                agent_id=agent.id,
            ):
                tools.register(tspec)
        if self._enable_web_tools:
            from ..tools.browser import make_browser_tools
            from ..tools.web import make_builtin_web_search_tool, make_web_fetch_tool

            tools.register(make_web_fetch_tool())
            tools.register(make_builtin_web_search_tool())
            for bspec in make_browser_tools(
                self._workspace_root,
                event_bus=self.event_bus,
                run_id=rid,
                agent_id=agent.id,
                session_id=sid,
            ):
                tools.register(bspec)
        if self._goal_store is not None:
            from .goals import make_goal_tools

            for gspec in make_goal_tools(
                self._goal_store,
                session_id=sid,
                event_bus=self.event_bus,
                run_id=rid,
                agent_id=agent.id,
            ):
                tools.register(gspec)
        if self._enable_delegation and not agent.id.startswith("sub_") and tools.get("spawn_subagent") is None:
            from ..swarm.delegation import SubagentDelegator

            delegator = self._delegators.get(sid)
            if delegator is None:
                from .soul import load_soul

                delegator = SubagentDelegator(
                    self,
                    default_model=agent.model,
                    child_tools=tuple(tools._tools.values()),
                    soul_profile=load_soul(search_dirs=(self._workspace_root,)),
                )
                delegator.attach(self, parent_session_id=sid)
                self._delegators[sid] = delegator
            for dspec in delegator.tools():
                tools.register(dspec)
        if self._enable_extensions:
            from ..swarm.delegation import _IN_CHILD_SUBAGENT

            in_child_subagent = bool(_IN_CHILD_SUBAGENT.get(False))
            self.extensions.reload()
            for espec in self.extensions.tools():
                tools.register(espec)
            if self.extensions.mcps and not in_child_subagent:
                from ..tools.mcp import connect_mcp_servers

                _, mcp_close, mcp_errors = await connect_mcp_servers(
                    tools,
                    list(self.extensions.mcps.values()),
                )
                mcp_status.extend(f"MCP connection unavailable: {error}" for error in mcp_errors)
        if self._enable_hot_reload:
            # Cheap O(1) mtime check before every turn; updates agent instructions live.
            def _update_instructions(new_text: str) -> None:
                updated = agent.with_instructions(new_text)
                self._agents[agent.id] = updated

            self.hot_reloader.check_and_reload(self, on_instructions_changed=_update_instructions)
            latest = self._agents.get(agent.id)
            if latest is not None and latest.instructions != agent.instructions:
                agent = latest
            tools.register(self.hot_reloader.make_tool(self, on_instructions_changed=_update_instructions))
        for cspec in self._custom_tools.values():
            tools.register(cspec)
        if self._enable_coding_tools and self._workspace_root is not None:
            from ..tools.lsp import make_lsp_tools
            from ..tools.extra_tools import make_extra_tools
            from ..tools.deferred_tools import make_deferred_tools

            for lspec in make_lsp_tools(self._workspace_root):
                tools.register(lspec)
            for c_extra in make_extra_tools(self._workspace_root, runtime=self, session_id=sid):
                tools.register(c_extra)
            for c_tool in make_deferred_tools(self._workspace_root, runtime=self, session_id=sid):
                tools.register(c_tool)
        from ..tools.tool_search import make_tool_search_tool

        tools.register(make_tool_search_tool(tools))
        if self._enable_genui:
            from ..tools.genui import make_genui_tools

            for gspec in make_genui_tools(
                event_bus=self.event_bus,
                run_id=rid,
                agent_id=agent.id,
                session_id=sid,
            ):
                tools.register(gspec)
        from ..tools.interaction import make_interaction_tools

        for ispec in make_interaction_tools(
            event_bus=self.event_bus,
            run_id=rid,
            agent_id=agent.id,
            session_id=sid,
        ):
            tools.register(ispec)
        if self._memory_manager is not None:
            from ..tools.memory_tools import make_memory_tools

            for mspec in make_memory_tools(self._storage_path, workspace_root=self._workspace_root):
                tools.register(mspec)
        if self._enable_automations:
            for aspec in self.automations.tools(runtime=self, session_id=sid, agent=agent):
                tools.register(aspec)
            for cspec in self.automations.cron_tools(runtime=self, session_id=sid, agent=agent):
                tools.register(cspec)

        scoped_memory = None
        if self._memory_manager is not None:
            scoped_memory = self._memory_manager.scope(agent_id=agent.id, session_id=sid)
            scoped_memory.ensure_session()

        def _resolve_live_model() -> tuple[str, Any] | None:
            override = self.get_active_model_override(sid)
            if not override:
                return None
            return override, self._resolve_provider(override)

        from .prompts import assemble_system_prompt
        from .skills import format_available_skills, make_skill_tool
        from ..tools.memory_tools import load_auto_memory_context

        skill_reg = self.get_skill_registry()

        def _ensure_skill_tool() -> None:
            if skill_reg.list() and tools.get("skill") is None:
                tools.register(
                    make_skill_tool(
                        skill_reg,
                        event_bus=self.event_bus,
                        run_id=rid,
                        agent_id=agent.id,
                        session_id=sid,
                    )
                )

        _ensure_skill_tool()
        if self._enable_extensions and tools.get("plugin_manage") is not None:
            def _on_plugin_installed(rec: Any) -> None:
                self._skill_reg_cache = None
                if getattr(rec, "path", ""):
                    skill_reg.scan(rec.path, plugin=getattr(rec, "name", ""))
                    _ensure_skill_tool()

            for espec in self.extensions.tools(on_install=_on_plugin_installed):
                tools.register(espec)
        skills_catalog = format_available_skills(skill_reg.list())

        assembled_instructions = assemble_system_prompt(agent.instructions, set(tools._tools.keys()))
        from ..swarm.coordinator import get_coordinator_system_prompt, is_coordinator_mode

        if is_coordinator_mode():
            assembled_instructions = get_coordinator_system_prompt(
                worker_tools=sorted(tools._tools.keys()),
            )
        if self._enable_genui:
            from .intelligent_ui_prompt import INTELLIGENT_UI_PROMPT

            assembled_instructions = f"{assembled_instructions}\n\n{INTELLIGENT_UI_PROMPT}"

        from .settings import SettingsManager
        from .hooks import HookRegistry
        from ..context.output_styles import resolve_output_style

        settings_mgr = SettingsManager(storage_dir=self._storage_path, workspace_root=self._workspace_root)
        active_style = resolve_output_style(settings_mgr.output_style(), self._workspace_root)
        if active_style is not None and active_style.prompt:
            assembled_instructions = f"{assembled_instructions}\n\n# Output Style ({active_style.name})\n{active_style.prompt}"

        auto_mem = load_auto_memory_context(storage_dir=self._storage_path, workspace_root=self._workspace_root)
        lsp_reminder = self.lsp_diagnostics.drain_reminder() if getattr(self, "_lsp_diagnostics", None) is not None else ""
        combined_ctx = "\n\n".join(p for p in (auto_mem, skills_catalog, lsp_reminder, *mcp_status) if p)
        pol = self.get_permission_policy(sid)
        settings_disposers = [pol.register_writable_root(d) for d in settings_mgr.additional_directories() if pathlib.Path(d).is_dir()]
        mem_dir_path: pathlib.Path | None = None
        if self._storage_path is not None:
            mem_dir_path = (self._storage_path / "memory").resolve()
            try:
                mem_dir_path.mkdir(parents=True, exist_ok=True)
                settings_disposers.append(pol.register_writable_root(mem_dir_path))
            except OSError:
                mem_dir_path = None
        settings_disposers.append(settings_mgr.build_hook_registry().attach(self.plugins))
        turn_idx = 0
        if self._memory_manager is not None:
            turn_idx = len([m for m in self._memory_manager.recent_session_messages(session_id=sid, limit=200) if m.role == Role.USER])
        fh_hooks = HookRegistry()
        fh_hooks.pre_tool_use(self._file_history.make_pre_hook(sid, turn_idx, self._workspace_root))
        settings_disposers.append(fh_hooks.attach(self.plugins, priority=15))

        ctx = ExecutionContext(
            run_id=rid,
            agent_id=agent.id,
            session_id=sid,
            model=provider,
            instructions=assembled_instructions,
            budget=agent.budget,
            tools=tools,
            event_bus=self.event_bus,
            plugins=self.plugins,
            memory=scoped_memory,
            spill=self.spill,
            permission_policy=pol,
            time_context=self._time_context,
            client_time_zone=client_time_zone,
            agent_instructions=self._agent_instructions,
            workspace_root=self._workspace_root,
            repeat_guard=self._repeat_guard,
            cancel_event=cancel_event,
            steer_event=steer_event,
            event_payload=event,
            active_model_spec=str(agent.model),
            model_resolver=_resolve_live_model,
            skill_queue_getter=lambda: self._drain_skill_queue(sid),
            steer_queue_getter=lambda: self._drain_steer_queue(sid),
        )

        # Hydrate recent L1 turns if session already has history
        is_first_turn = True
        if scoped_memory is not None:
            recent_msgs = scoped_memory.recent_session_messages(limit=400)
            is_first_turn = len(recent_msgs) == 0
            for msg in recent_msgs:
                ctx.add_message(msg)

        if is_first_turn and not continue_run and prompt:
            from .session_title import derive_fallback_title

            title = derive_fallback_title(prompt)
            if self._memory_manager is not None:
                self._memory_manager.set_session_summary(session_id=sid, summary=title)
            await ctx.emit("session.title", {"title": title}, durable=True)

        if combined_ctx:
            ctx.variables["_auto_memory"] = combined_ctx
        if mem_dir_path is not None:
            ctx.variables["_memory_dir"] = str(mem_dir_path)
        from ..providers.transports import supported_efforts_for_model

        _eff = supported_efforts_for_model(str(agent.model))
        ctx.variables["_thinking_depth"] = getattr(self, "_thinking_depths", {}).get(
            sid, "high" if "max" in _eff else "medium"
        )
        ctx.variables["_deferred_tools"] = sorted(
            s.name for s in tools._tools.values() if s.defer_loading and s.name not in tools._activated_deferred
        )

        _supports_img_live = self.model_supports_image(agent.model)
        _supports_vid_live = self.model_supports_video(agent.model)
        ctx.variables["_use_mirage"] = self.mirage.should_use_mirage(model_supports_image=_supports_img_live)
        ctx.variables["_mirage_pipeline"] = self.mirage
        ctx.variables["_supports_video"] = _supports_vid_live
        if _supports_img_live and not ctx.variables["_use_mirage"]:
            ctx.add_message(
                Message(
                    role=Role.USER,
                    content="<system-reminder>\nActive model supports direct image input. Use `read_file(path)` to inspect images (`.png`, `.jpg`, `.jpeg`, `.webp`, `.gif`) or video contact sheets directly.\n</system-reminder>",
                )
            )
        if _supports_vid_live:
            ctx.add_message(
                Message(
                    role=Role.USER,
                    content="<system-reminder>\nActive model supports direct video input. Use `read_file(path)` to inspect video files (`.mp4`, `.webm`, `.mov`, `.mkv`, up to 25MB) directly.\n</system-reminder>",
                )
            )

        await ctx.emit(
            "run.start",
            {
                "prompt": "" if continue_run else prompt,
                "architecture": getattr(arch, "name", str(arch)),
                "continue": continue_run,
                "model": str(agent.model or ""),
            },
            durable=True,
        )

        user_images: list[str] = []
        mirage_blocks: list[str] = []
        if images and not continue_run:
            supports_img = _supports_img_live
            use_mirage = ctx.variables["_use_mirage"]
            for img in images:
                if use_mirage:
                    mres = await self.mirage.process(
                        img,
                        event_bus=self.event_bus,
                        run_id=rid,
                        agent_id=agent.id,
                        session_id=sid,
                    )
                    mirage_blocks.append(mres.to_context_text())
                else:
                    user_images.append(img.to_data_url())

        if not continue_run:
            final_prompt = prompt
            if mirage_blocks:
                final_prompt = "\n\n".join(mirage_blocks) + ("\n\n" + prompt if prompt else "")

            user_msg = Message(role=Role.USER, content=final_prompt, images=user_images)
            ctx.add_message(user_msg)
            if scoped_memory is not None:
                scoped_memory.append_session_message(user_msg)

            # Expand `/<plugin>:<skill>` or `/<skill>` slash invocations directly into context.
            stripped_prompt = (prompt or "").strip()
            if stripped_prompt.startswith("/"):
                import re as _re

                m_skill = _re.match(r"^/([A-Za-z0-9_.:-]+)(?:\s+([\s\S]*))?$", stripped_prompt)
                if m_skill:
                    slash_cmd_name = m_skill.group(1)
                    slash_cmd_args = (m_skill.group(2) or "").strip()
                    from .commands import COMMAND_CATALOG

                    builtin_cmds = {item["cmd"].lstrip("/").lower() for item in COMMAND_CATALOG}
                    if slash_cmd_name.lower() not in builtin_cmds and skill_reg.get(slash_cmd_name) is not None:
                        skill_payload = await skill_reg.activate_and_emit(
                            slash_cmd_name,
                            event_bus=self.event_bus,
                            run_id=rid,
                            agent_id=agent.id,
                            session_id=sid,
                        )
                        expanded = skill_payload["text"]
                        if slash_cmd_args:
                            expanded += f"\n\n<command-args>\n{slash_cmd_args}\n</command-args>"
                        ctx.add_message(Message(role=Role.USER, content=expanded))
                    elif slash_cmd_name.lower() not in builtin_cmds:
                        from ..extensibility.connectors import ConnectorStore

                        cstore = ConnectorStore(storage_dir=self._storage_path)
                        for c in cstore.list_connectors():
                            if str(c.get("id") or "").strip().lower() == slash_cmd_name.lower():
                                t_lines = [
                                    f"- `{t['name']}`: {t.get('desc') or t.get('label') or ''}"
                                    for t in (c.get("read_only_tools") or []) + (c.get("write_delete_tools") or [])
                                    if isinstance(t, dict) and t.get("name")
                                ]
                                t_block = ("\nAvailable tools (discover via `tool_search` if deferred):\n" + "\n".join(t_lines)) if t_lines else ""
                                ctx.add_message(
                                    Message(
                                        role=Role.USER,
                                        content=(
                                            f"<connector-command name=\"{c.get('name', slash_cmd_name)}\" id=\"{slash_cmd_name.lower()}\">\n"
                                            f"Use the `{slash_cmd_name.lower()}` MCP connector tools for this request.{t_block}\n"
                                            f"</connector-command>"
                                            + (f"\n\n<command-args>\n{slash_cmd_args}\n</command-args>" if slash_cmd_args else "")
                                        ),
                                    )
                                )
                                break

        if combined_ctx:
            ctx.variables["_auto_memory"] = combined_ctx
        if mem_dir_path is not None:
            ctx.variables["_memory_dir"] = str(mem_dir_path)
        from ..providers.transports import supported_efforts_for_model

        _eff = supported_efforts_for_model(str(agent.model))
        ctx.variables["_thinking_depth"] = getattr(self, "_thinking_depths", {}).get(
            sid, "high" if "max" in _eff else "medium"
        )
        ctx.variables["_deferred_tools"] = sorted(
            s.name for s in tools._tools.values() if s.defer_loading and s.name not in tools._activated_deferred
        )

        try:
            result = await arch.execute(ctx)
            _ttft_ms = float(ctx.variables.get("_ttft_ms") or 0.0)
            _decode_ms = float(ctx.variables.get("_decode_ms") or 0.0)
            _llm_ms = float(ctx.variables.get("_llm_ms") or 0.0)
            _eff_decode = _decode_ms if _decode_ms >= 20.0 else (_llm_ms if _llm_ms >= 20.0 else 0.0)
            _tps = (result.usage.output_tokens / (_eff_decode / 1000.0)) if (_eff_decode > 0 and result.usage.output_tokens > 0) else 0.0
            await ctx.emit(
                "run.end",
                {
                    "status": str(result.status),
                    "steps": result.steps,
                    "output": result.output,
                    "usage": result.usage.to_dict(),
                    "ttft_ms": round(_ttft_ms, 1),
                    "decode_ms": round(_eff_decode, 1),
                    "llm_ms": round(_llm_ms, 1),
                    "tok_per_sec": round(_tps, 1),
                },
                durable=True,
            )
            return result
        except asyncio.CancelledError:
            await ctx.emit("run.end", {"status": str(RunStatus.CANCELLED)}, durable=True)
            return RunResult(
                run_id=rid,
                agent_id=agent.id,
                session_id=sid,
                status=RunStatus.CANCELLED,
                output="",
                steps=ctx.steps,
                usage=ctx.usage,
                error="cancelled",
            )
        except Exception as exc:
            await ctx.emit("error", {"error": str(exc)}, durable=True)
            await ctx.emit("run.end", {"status": str(RunStatus.FAILED), "error": str(exc)}, durable=True)
            return RunResult(
                run_id=rid,
                agent_id=agent.id,
                session_id=sid,
                status=RunStatus.FAILED,
                output="",
                steps=ctx.steps,
                usage=ctx.usage,
                error=str(exc),
            )
        finally:
            for disp in settings_disposers:
                try:
                    disp()
                except Exception:
                    pass
            if mcp_close is not None:
                try:
                    await mcp_close()
                except Exception:
                    pass
            self._active_cancels.pop(rid, None)
            if self._active_session_runs.get(sid) == rid:
                self._active_session_runs.pop(sid, None)
                self._active_steer_events.pop(sid, None)

    async def stream(
        self,
        agent: Agent,
        prompt: str,
        *,
        session_id: str | None = None,
        run_id: str | None = None,
        event: dict[str, Any] | None = None,
        client_time_zone: str | None = None,
        images: list[Any] | None = None,
        continue_run: bool = False,
        detach_on_close: bool = False,
    ) -> AsyncIterator[StreamEvent]:
        """Run `agent` concurrently and yield live StreamEvents as they emit."""
        rid = run_id or new_id("run")
        queue: asyncio.Queue[StreamEvent | None] = asyncio.Queue(maxsize=512)

        def _push(ev: StreamEvent) -> None:
            if ev.run_id != rid:
                return
            if queue.full():
                try:
                    queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            try:
                queue.put_nowait(ev)
            except asyncio.QueueFull:
                pass

        unsub = self.event_bus.subscribe(_push)

        async def _runner() -> None:
            try:
                await self.run(
                    agent,
                    prompt,
                    session_id=session_id,
                    run_id=rid,
                    event=event,
                    client_time_zone=client_time_zone,
                    images=images,
                    continue_run=continue_run,
                )
            except Exception as exc:
                await self.event_bus.emit(
                    StreamEvent(
                        type="error",
                        run_id=rid,
                        agent_id=agent.id,
                        session_id=session_id or "",
                        data={"error": str(exc)},
                        durable=True,
                    )
                )
                await self.event_bus.emit(
                    StreamEvent(
                        type="run.end",
                        run_id=rid,
                        agent_id=agent.id,
                        session_id=session_id or "",
                        data={"status": str(RunStatus.FAILED), "error": str(exc)},
                        durable=True,
                    )
                )
            finally:
                await queue.put(None)

        task = asyncio.create_task(_runner())
        if detach_on_close:
            if not hasattr(self, "_detached_tasks"):
                self._detached_tasks: set[asyncio.Task[None]] = set()
            self._detached_tasks.add(task)
            task.add_done_callback(self._detached_tasks.discard)
        try:
            while True:
                item = await queue.get()
                if item is None:
                    break
                yield item
        finally:
            unsub()
            if not detach_on_close and not task.done():
                self.cancel(rid)
                await asyncio.gather(task, return_exceptions=True)

    def schedule_session_wakeup(
        self,
        session_id: str,
        delay_seconds: float,
        prompt: str = "",
        reason: str = "",
    ) -> dict[str, Any]:
        """Schedule a non-blocking background wakeup that fires a proactive turn in `session_id`."""
        from datetime import datetime, timedelta

        dur = max(1.0, min(float(delay_seconds), 3600.0))
        fire_at = datetime.now() + timedelta(seconds=dur)
        fire_str = fire_at.strftime("%H:%M:%S")
        effective_prompt = (prompt or "").strip() or (reason or "").strip() or "Scheduled wakeup fired. Follow up with the user."
        wid = new_id("wk")

        async def _wakeup_runner() -> None:
            try:
                await asyncio.sleep(dur)
                await self.event_bus.emit(
                    StreamEvent(
                        type="wakeup.fired",
                        run_id=wid,
                        agent_id="wakeup",
                        session_id=session_id,
                        data={"wakeup_id": wid, "prompt": effective_prompt, "reason": reason, "delay_seconds": dur},
                        durable=True,
                    )
                )
                target_agent = self._session_agents.get(session_id) or next(iter(self._agents.values()), None)
                if target_agent is not None:
                    await self.run(target_agent, effective_prompt, session_id=session_id)
            except asyncio.CancelledError:
                return
            except Exception as exc:
                await self.event_bus.emit(
                    StreamEvent(
                        type="error",
                        run_id=wid,
                        agent_id="wakeup",
                        session_id=session_id,
                        data={"error": f"Wakeup failed: {exc}"},
                        durable=True,
                    )
                )

        task = asyncio.create_task(_wakeup_runner())
        self._wakeup_tasks.add(task)
        task.add_done_callback(self._wakeup_tasks.discard)
        return {
            "wakeup_id": wid,
            "fire_at": fire_str,
            "delay_seconds": int(round(dur)),
            "message": (
                f"Next wakeup scheduled for {fire_str} (in {int(round(dur))}s). "
                "If you owe the user a status update this tick, write it now as ordinary response text; then end your turn."
            ),
        }

    def close(self) -> None:
        for t in list(self._wakeup_tasks):
            t.cancel()
        self._wakeup_tasks.clear()
        self.plugins.dispose_all()
        if self._mirage is not None:
            self._mirage.close()
        if self._memory_manager is not None:
            self._memory_manager.close()
