# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/streaming/server.py - Zero-dependency asyncio HTTP SSE server for Web UI and TUI backends.

"""Zero-dependency asyncio HTTP SSE server for Web UI and TUI backends..ts`) and
opencode (`packages/server/src/event-feed.ts`). Supports:
- `GET  /health` -> readiness JSON
- `GET  /events` -> live SSE event feed with `Last-Event-ID` replay
- `POST /runs/stream` -> start an agent run and stream its SSE frames
- `POST /runs/{run_id}/cancel` -> cancel an active run
"""

from __future__ import annotations

import asyncio
import json
from typing import Any
from urllib.parse import parse_qs, urlsplit

from ..core.agent import Agent
from ..core.runtime import Runtime
from ..core.types import new_id
from .protocol import encode_sse


class SSEServer:
    """Lightweight stdlib asyncio HTTP/1.1 SSE server bound to a Runtime."""

    def __init__(
        self,
        runtime: Runtime,
        *,
        host: str = "127.0.0.1",
        port: int = 8765,
        default_agent: Agent | None = None,
    ) -> None:
        self.runtime = runtime
        self.host = host
        self.port = port
        self.default_agent = default_agent
        self._server: asyncio.AbstractServer | None = None
        self._live_models_cache: dict[str, tuple[float, list[str]]] = {}
        from ..tools.interaction import set_interactive_question_mode

        set_interactive_question_mode(True)

    def _persist_settings(self) -> None:
        storage = getattr(self.runtime, "_storage_path", None)
        if storage is None:
            return
        try:
            storage.mkdir(parents=True, exist_ok=True)
            model_spec = str(self.default_agent.model) if self.default_agent is not None else ""
            data = {
                "model": model_spec,
                "mirage_enabled": bool(self.runtime.mirage.enabled),
                "time_context": self.runtime._time_context is not None,
                "genui_enabled": bool(self.runtime._enable_genui),
                "workspace_root": str(self.runtime._workspace_root),
            }
            (storage / "ui_settings.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
        except OSError:
            pass

    def _fetch_live_models(self, prof: Any, refresh: bool = False, timeout: float = 4.0) -> list[str]:
        """Fetch live model IDs from OpenAI-compatible `{base_url}/models` with a 5-minute cache."""
        import time
        from urllib.request import Request, urlopen

        if getattr(prof, "transport", "") != "openai_compat":
            return []
        base_url = str(getattr(prof, "base_url", "") or "").rstrip("/")
        api_key = prof.resolve_api_key()
        if not base_url or not api_key:
            return []
        now = time.monotonic()
        cached = self._live_models_cache.get(prof.id)
        if not refresh and cached is not None and (now - cached[0]) < 300.0:
            return cached[1]
        url = base_url + ("/models" if not base_url.endswith("/models") else "")
        req = Request(url, headers={"Authorization": f"Bearer {api_key}", "Accept": "application/json"})
        try:
            with urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
        except Exception:
            return cached[1] if cached is not None else []
        items = data.get("data") if isinstance(data, dict) else (data if isinstance(data, list) else [])
        ids: list[str] = []
        if isinstance(items, list):
            from ..providers.catalog import record_context_window

            for entry in items:
                if isinstance(entry, dict) and entry.get("id"):
                    mid = str(entry["id"])
                    ids.append(mid)
                    for key in ("context_window", "context_length", "max_model_len", "max_context_length", "input_token_limit"):
                        val = entry.get(key)
                        if isinstance(val, int) and not isinstance(val, bool) and val > 0:
                            record_context_window(prof.id, mid, val)
                            break
                elif isinstance(entry, str):
                    ids.append(entry)
        ids.sort()
        self._live_models_cache[prof.id] = (now, ids)
        return ids

    async def start(self) -> tuple[str, int]:
        self._server = await asyncio.start_server(self._handle_client, self.host, self.port)
        sock = self._server.sockets[0]
        addr, actual_port = sock.getsockname()[:2]
        self.port = int(actual_port)
        return str(addr), self.port

    async def stop(self) -> None:
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
            self._server = None

    async def _send_json(self, writer: asyncio.StreamWriter, status: str, body: dict[str, Any]) -> None:
        raw = json.dumps(body).encode("utf-8")
        headers = (
            f"HTTP/1.1 {status}\r\n"
            "Content-Type: application/json\r\n"
            f"Content-Length: {len(raw)}\r\n"
            "Access-Control-Allow-Origin: *\r\n"
            "Connection: close\r\n\r\n"
        ).encode("ascii")
        writer.write(headers + raw)
        await writer.drain()

    async def _write_sse_headers(self, writer: asyncio.StreamWriter) -> None:
        headers = (
            "HTTP/1.1 200 OK\r\n"
            "Content-Type: text/event-stream; charset=utf-8\r\n"
            "Cache-Control: no-cache\r\n"
            "Connection: keep-alive\r\n"
            "Access-Control-Allow-Origin: *\r\n"
            "X-Accel-Buffering: no\r\n\r\n"
        ).encode("ascii")
        writer.write(headers)
        await writer.drain()

    async def _handle_client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            req_line = await asyncio.wait_for(reader.readline(), timeout=15.0)
            if not req_line:
                return
            parts = req_line.decode("ascii", errors="replace").strip().split(" ")
            if len(parts) < 2:
                return
            method, target = parts[0], parts[1]

            headers: dict[str, str] = {}
            while True:
                line = await reader.readline()
                if not line or line in (b"\r\n", b"\n"):
                    break
                text = line.decode("latin-1").strip()
                if ":" in text:
                    k, v = text.split(":", 1)
                    headers[k.strip().lower()] = v.strip()

            body = b""
            cl = headers.get("content-length")
            if cl and cl.isdigit():
                cl_int = int(cl)
                if cl_int > 16 * 1024 * 1024:
                    await self._send_json(writer, "413 Payload Too Large", {"error": "Request body exceeds 16 MB limit"})
                    return
                body = await reader.readexactly(cl_int)

            parsed = urlsplit(target)
            path = parsed.path
            query = parse_qs(parsed.query)

            # Serve built React Web UI (`web-app/dist`) with fallback to vanilla `web/`.
            if method == "GET" and (path == "/" or path.startswith("/web/") or path.startswith("/assets/")):
                import pathlib

                repo_root = pathlib.Path(__file__).resolve().parents[3]
                candidates = (
                    pathlib.Path.cwd() / "web-app" / "dist",
                    repo_root / "web-app" / "dist",
                    pathlib.Path.cwd() / "web",
                    repo_root / "web",
                )
                web_root = next((c for c in candidates if c.is_dir()), repo_root / "web")
                if path == "/":
                    rel = "index.html"
                elif path.startswith("/assets/"):
                    rel = path.lstrip("/")
                else:
                    rel = path[len("/web/") :]
                asset = (web_root / rel).resolve()
                if asset.is_relative_to(web_root.resolve()) and asset.is_file():
                    ctype_map = {
                        ".html": "text/html; charset=utf-8",
                        ".css": "text/css; charset=utf-8",
                        ".js": "application/javascript; charset=utf-8",
                        ".svg": "image/svg+xml",
                        ".json": "application/json",
                        ".png": "image/png",
                    }
                    ctype = ctype_map.get(asset.suffix.lower(), "application/octet-stream")
                    raw = asset.read_bytes()
                    hdrs = (
                        f"HTTP/1.1 200 OK\r\n"
                        f"Content-Type: {ctype}\r\n"
                        f"Content-Length: {len(raw)}\r\n"
                        "Cache-Control: no-cache\r\n"
                        "Connection: close\r\n\r\n"
                    ).encode("ascii")
                    writer.write(hdrs + raw)
                    await writer.drain()
                    return
                await self._send_json(writer, "404 Not Found", {"error": f"Web asset not found: {path}"})
                return

            # Optional bearer token protection (enabled whenever MICRO_HARNESS_API_TOKEN is set).
            import hmac
            import os

            req_token = os.environ.get("MICRO_HARNESS_API_TOKEN", "").strip()
            if req_token and path != "/health":
                auth_hdr = headers.get("authorization", "")
                provided = auth_hdr[7:].strip() if auth_hdr.lower().startswith("bearer ") else ""
                if not hmac.compare_digest(provided, req_token):
                    await self._send_json(writer, "401 Unauthorized", {"error": "Invalid or missing bearer token"})
                    return

            if method == "GET" and path == "/health":
                model_spec = str(self.default_agent.model) if self.default_agent is not None else ""
                provider_id = ""
                model_id = model_spec
                if ":" in model_spec:
                    provider_id, model_id = model_spec.split(":", 1)
                from ..providers.catalog import resolve_context_window

                context_window = resolve_context_window(provider_id, model_id)
                await self._send_json(
                    writer,
                    "200 OK",
                    {
                        "ok": True,
                        "last_seq": self.runtime.event_bus.last_seq,
                        "model": model_spec,
                        "provider": provider_id,
                        "model_id": model_id,
                        "context_window": context_window,
                        "mirage_enabled": self.runtime.mirage.enabled,
                        "time_context": self.runtime._time_context is not None,
                        "genui_enabled": bool(self.runtime._enable_genui),
                        "workspace_root": str(self.runtime._workspace_root),
                    },
                )
                return

            if method == "GET" and path == "/settings":
                model_spec = str(self.default_agent.model) if self.default_agent is not None else ""
                provider_id, model_id = (model_spec.split(":", 1) if ":" in model_spec else ("", model_spec))
                from ..providers.catalog import resolve_context_window
                from ..providers.transports import supported_efforts_for_model

                efforts = list(supported_efforts_for_model(model_spec))
                await self._send_json(
                    writer,
                    "200 OK",
                    {
                        "model": model_spec,
                        "provider": provider_id,
                        "model_id": model_id,
                        "context_window": resolve_context_window(provider_id, model_id),
                        "supported_efforts": efforts,
                        "default_effort": "high" if "max" in efforts else "medium",
                        "mirage_enabled": self.runtime.mirage.enabled,
                        "time_context": self.runtime._time_context is not None,
                        "genui_enabled": bool(self.runtime._enable_genui),
                        "permission_mode": str(self.runtime._default_permission_mode),
                        "workspace_root": str(self.runtime._workspace_root),
                    },
                )
                return

            if method == "POST" and path == "/settings":
                payload = json.loads(body.decode("utf-8")) if body else {}
                if "mirage_enabled" in payload:
                    self.runtime.set_mirage_enabled(bool(payload["mirage_enabled"]))
                if "genui_enabled" in payload:
                    self.runtime.set_genui_enabled(bool(payload["genui_enabled"]))
                if "time_context" in payload:
                    want_tc = bool(payload["time_context"])
                    if want_tc and self.runtime._time_context is None:
                        self.runtime.enable_time_context()
                    elif not want_tc:
                        self.runtime._time_context = None
                if "model" in payload and payload["model"] and self.default_agent is not None:
                    new_model = str(payload["model"])
                    self.default_agent = self.default_agent.with_model(new_model)
                    self.runtime.set_active_model(new_model, session_id=payload.get("session_id"))
                if "api_key" in payload and payload.get("provider"):
                    import os
                    from ..providers.catalog import get_provider

                    prof = get_provider(str(payload["provider"]))
                    if prof and prof.env:
                        os.environ[prof.env[0]] = str(payload["api_key"])
                self._persist_settings()
                model_spec = str(self.default_agent.model) if self.default_agent is not None else ""
                provider_id, model_id = (model_spec.split(":", 1) if ":" in model_spec else ("", model_spec))
                from ..providers.catalog import resolve_context_window

                from ..providers.transports import supported_efforts_for_model

                efforts = list(supported_efforts_for_model(model_spec))
                await self._send_json(
                    writer,
                    "200 OK",
                    {
                        "ok": True,
                        "model": model_spec,
                        "provider": provider_id,
                        "model_id": model_id,
                        "context_window": resolve_context_window(provider_id, model_id),
                        "supported_efforts": efforts,
                        "default_effort": "high" if "max" in efforts else "medium",
                        "mirage_enabled": self.runtime.mirage.enabled,
                        "time_context": self.runtime._time_context is not None,
                        "genui_enabled": bool(self.runtime._enable_genui),
                    },
                )
                return

            if method == "POST" and path.startswith("/sessions/") and path.endswith("/thinking"):
                sid = path[len("/sessions/") : -len("/thinking")]
                payload = json.loads(body.decode("utf-8")) if body else {}
                depth = str(payload.get("depth", "high")).lower()
                if depth not in ("off", "low", "medium", "high", "xhigh", "max"):
                    await self._send_json(writer, "400 Bad Request", {"error": "depth must be off|low|medium|high|xhigh|max"})
                    return
                if not hasattr(self.runtime, "_thinking_depths"):
                    self.runtime._thinking_depths = {}
                self.runtime._thinking_depths[sid] = depth
                await self._send_json(writer, "200 OK", {"session_id": sid, "thinking_depth": depth})
                return

            if method == "GET" and path == "/workspace":
                await self._send_json(
                    writer,
                    "200 OK",
                    {
                        "workspace_root": str(self.runtime._workspace_root),
                        "recent": self.runtime.list_recent_workspaces(),
                    },
                )
                return

            if method == "POST" and path == "/workspace":
                payload = json.loads(body.decode("utf-8")) if body else {}
                new_path = str(payload.get("path", "")).strip()
                if not new_path:
                    await self._send_json(writer, "400 Bad Request", {"error": "path is required"})
                    return
                try:
                    resolved = await self.runtime.set_workspace_root(new_path)
                except ValueError as exc:
                    await self._send_json(writer, "400 Bad Request", {"error": str(exc)})
                    return
                self._persist_settings()
                await self._send_json(
                    writer,
                    "200 OK",
                    {
                        "ok": True,
                        "workspace_root": str(resolved),
                        "recent": self.runtime.list_recent_workspaces(),
                    },
                )
                return

            if method == "GET" and path == "/workspace/browse":
                import pathlib

                raw = query.get("path", [""])[0].strip()
                target = pathlib.Path(raw).expanduser().resolve() if raw else self.runtime._workspace_root
                if not target.exists() or not target.is_dir():
                    target = self.runtime._workspace_root
                dirs: list[dict[str, str]] = []
                try:
                    for entry in sorted(target.iterdir(), key=lambda p: p.name.lower()):
                        if entry.is_dir() and not entry.name.startswith("."):
                            dirs.append({"name": entry.name, "path": str(entry)})
                except PermissionError:
                    pass
                parent = str(target.parent) if target.parent != target else ""
                home = pathlib.Path.home()
                shortcuts: list[dict[str, str]] = [{"name": "Home", "path": str(home)}]
                for extra in ("Desktop", "Documents", "Downloads", "OneDrive"):
                    cand = home / extra
                    if cand.is_dir():
                        shortcuts.append({"name": extra, "path": str(cand)})
                await self._send_json(
                    writer,
                    "200 OK",
                    {
                        "current": str(target),
                        "parent": parent,
                        "shortcuts": shortcuts,
                        "dirs": dirs[:200],
                    },
                )
                return

            if method == "GET" and path == "/presets":
                await self._send_json(writer, "200 OK", {"presets": self.runtime.list_permission_presets()})
                return

            if method == "GET" and path == "/automations":
                await self._send_json(writer, "200 OK", {"data": [r.to_dict() for r in self.runtime.automations.list()]})
                return

            if method == "POST" and path == "/automations":
                payload = json.loads(body.decode("utf-8")) if body else {}
                try:
                    rec = self.runtime.automations.create(
                        name=str(payload.get("name", "Automation")),
                        trigger=dict(payload.get("trigger") or {}),
                        action=dict(payload.get("action") or {}),
                        session_id=str(payload.get("session_id") or ""),
                    )
                except Exception as exc:
                    await self._send_json(writer, "400 Bad Request", {"error": str(exc)})
                    return
                await self._send_json(writer, "200 OK", {"data": rec.to_dict()})
                return

            if path.startswith("/automations/"):
                rest = path[len("/automations/") :]
                parts_a = [p for p in rest.split("/") if p]
                aid = parts_a[0] if parts_a else ""
                sub = parts_a[1] if len(parts_a) > 1 else ""
                if method == "GET" and not sub:
                    rec = self.runtime.automations.get(aid)
                    if rec is None:
                        await self._send_json(writer, "404 Not Found", {"error": f"Automation not found: {aid}"})
                        return
                    await self._send_json(writer, "200 OK", {"data": rec.to_dict()})
                    return
                if method == "POST" and sub == "pause":
                    try:
                        rec = self.runtime.automations.pause(aid)
                    except KeyError as exc:
                        await self._send_json(writer, "404 Not Found", {"error": str(exc)})
                        return
                    await self._send_json(writer, "200 OK", {"data": rec.to_dict()})
                    return
                if method == "POST" and sub == "resume":
                    try:
                        rec = self.runtime.automations.resume(aid)
                    except KeyError as exc:
                        await self._send_json(writer, "404 Not Found", {"error": str(exc)})
                        return
                    await self._send_json(writer, "200 OK", {"data": rec.to_dict()})
                    return
                if method == "POST" and sub == "run":
                    try:
                        rec = await self.runtime.automations.execute_one(
                            aid, runtime=self.runtime, agent=self.default_agent, reschedule=False
                        )
                    except KeyError as exc:
                        await self._send_json(writer, "404 Not Found", {"error": str(exc)})
                        return
                    await self._send_json(writer, "200 OK", {"data": rec.to_dict()})
                    return
                if method == "DELETE" and not sub:
                    deleted = self.runtime.automations.delete(aid)
                    await self._send_json(writer, "200 OK", {"deleted": deleted, "id": aid})
                    return

            if method == "GET" and path == "/subagents":
                sid_filter = query.get("session_id", [""])[0].strip()
                delegators = getattr(self.runtime, "_delegators", {}) or {}
                items: list[dict[str, Any]] = []
                for psid, dlg in delegators.items():
                    if sid_filter and psid != sid_filter:
                        continue
                    for h in getattr(dlg, "handles", {}).values():
                        row = h.to_dict()
                        row["parent_session_id"] = psid
                        items.append(row)
                items.sort(key=lambda r: (0 if r.get("status") == "running" else 1, -float(r.get("elapsed_ms") or 0.0)))
                running_cnt = sum(1 for r in items if r.get("status") == "running")
                await self._send_json(writer, "200 OK", {"subagents": items, "running": running_cnt})
                return

            if method == "GET" and path == "/browser/state":
                from ..tools.browser import get_shared_browser_session

                sess = get_shared_browser_session(self.runtime._workspace_root)
                refresh = query.get("refresh", ["0"])[0] == "1"
                state = await sess.capture_live_frame() if (refresh and sess.active) else sess.state_dict()
                await self._send_json(writer, "200 OK", state)
                return

            if method == "POST" and path == "/browser/action":
                from ..tools.browser import get_shared_browser_session

                sess = get_shared_browser_session(self.runtime._workspace_root)
                payload = json.loads(body.decode("utf-8")) if body else {}
                act = str(payload.get("action") or "").strip().lower()
                url = str(payload.get("url") or "").strip()
                try:
                    if act == "open" and url:
                        await sess.open(url)
                    elif act == "back":
                        await sess.eval_js("history.back()")
                        await asyncio.sleep(0.25)
                    elif act == "forward":
                        await sess.eval_js("history.forward()")
                        await asyncio.sleep(0.25)
                    elif act == "reload":
                        await sess.eval_js("location.reload()")
                        await asyncio.sleep(0.3)
                    elif act == "close":
                        await sess.close()
                        await self._send_json(writer, "200 OK", sess.state_dict())
                        return
                    state = await sess.capture_live_frame()
                    await self._send_json(writer, "200 OK", state)
                except Exception as exc:
                    await self._send_json(writer, "400 Bad Request", {"error": str(exc)})
                return

            if method == "POST" and path.startswith("/sessions/") and path.endswith("/recap"):
                sid = path[len("/sessions/") : -len("/recap")].strip("/")
                if not sid:
                    await self._send_json(writer, "400 Bad Request", {"error": "session_id is required"})
                    return
                msgs = self.runtime.memory.recent_session_messages(session_id=sid, limit=30) if self.runtime.memory is not None else []
                from ..core.recap import generate_away_summary

                model_spec = self.runtime.get_active_model_override(sid) or (
                    self.default_agent.model if self.default_agent is not None else "mock:default"
                )
                provider = self.runtime._resolve_provider(model_spec)
                text = await generate_away_summary(provider, msgs)
                if text:
                    await self.runtime.event_bus.emit(
                        StreamEvent(
                            type="system.recap",
                            run_id=f"recap_{sid}",
                            agent_id="system",
                            session_id=sid,
                            data={"recap": text},
                            durable=True,
                        )
                    )
                await self._send_json(writer, "200 OK", {"ok": True, "recap": text})
                return

            if method == "GET" and path == "/reload/status":
                await self._send_json(writer, "200 OK", self.runtime.hot_reloader.status())
                return

            if method == "POST" and path == "/reload":
                payload = json.loads(body.decode("utf-8")) if body else {}
                force = bool(payload.get("force", True))

                def _apply(new_instructions: str) -> None:
                    if self.default_agent is not None:
                        self.default_agent = self.default_agent.with_instructions(new_instructions)

                result = self.runtime.hot_reloader.check_and_reload(
                    self.runtime,
                    force=force,
                    on_instructions_changed=_apply,
                )
                await self._send_json(writer, "200 OK", result)
                return

            if method == "GET" and path == "/extensions":
                await self._send_json(writer, "200 OK", self.runtime.extensions.snapshot())
                return

            if method == "POST" and path == "/extensions/plugins/install":
                payload = json.loads(body.decode("utf-8")) if body else {}
                src = str(payload.get("github_url") or payload.get("source") or "").strip()
                if not src:
                    await self._send_json(writer, "400 Bad Request", {"error": "github_url is required"})
                    return
                try:
                    rec = self.runtime.extensions.install_plugin(src, name=str(payload.get("name") or ""))
                except Exception as exc:
                    await self._send_json(writer, "400 Bad Request", {"error": str(exc)})
                    return
                await self._send_json(writer, "200 OK", {"ok": True, "plugin": rec.to_dict()})
                return

            if method == "POST" and path == "/extensions/plugins/toggle":
                payload = json.loads(body.decode("utf-8")) if body else {}
                try:
                    rec = self.runtime.extensions.toggle_plugin(str(payload.get("name", "")), bool(payload.get("enabled", True)))
                except KeyError as exc:
                    await self._send_json(writer, "404 Not Found", {"error": str(exc)})
                    return
                await self._send_json(writer, "200 OK", {"ok": True, "plugin": rec.to_dict()})
                return

            if method == "POST" and path == "/extensions/mcps/install":
                payload = json.loads(body.decode("utf-8")) if body else {}
                try:
                    rec = self.runtime.extensions.install_mcp(
                        str(payload.get("name", "")),
                        source=str(payload.get("source", "")),
                        command=str(payload.get("command", "")),
                        args=payload.get("args") if isinstance(payload.get("args"), list) else None,
                        url=str(payload.get("url", "")),
                    )
                except Exception as exc:
                    await self._send_json(writer, "400 Bad Request", {"error": str(exc)})
                    return
                await self._send_json(writer, "200 OK", {"ok": True, "mcp": rec.to_dict()})
                return

            if method == "POST" and path == "/extensions/mcps/toggle":
                payload = json.loads(body.decode("utf-8")) if body else {}
                try:
                    rec = self.runtime.extensions.toggle_mcp(str(payload.get("name", "")), bool(payload.get("enabled", True)))
                except KeyError as exc:
                    await self._send_json(writer, "404 Not Found", {"error": str(exc)})
                    return
                await self._send_json(writer, "200 OK", {"ok": True, "mcp": rec.to_dict()})
                return

            if method == "GET" and path == "/providers":
                from ..providers.catalog import get_provider, list_providers, provider_count

                q = query.get("q", [""])[0].lower()
                all_ids = list_providers()
                ids = [p for p in all_ids if not q or q in p.lower()]
                configured = [p for p in ids if (prof := get_provider(p)) is not None and bool(prof.resolve_api_key())]
                cfg_set = set(configured)
                ordered = sorted(ids, key=lambda p: (0 if p in cfg_set else 1, p))
                await self._send_json(
                    writer,
                    "200 OK",
                    {
                        "total": provider_count(),
                        "filtered": len(ordered),
                        "providers": ordered,
                        "configured": configured,
                    },
                )
                return

            if method == "GET" and path == "/models":
                from ..providers.catalog import get_provider, list_providers, resolve_context_window

                q = query.get("q", [""])[0].lower()
                refresh = query.get("refresh", ["0"])[0] == "1"
                active_spec = str(self.default_agent.model) if self.default_agent is not None else ""
                models_out: list[dict[str, Any]] = []
                seen_specs: set[str] = set()
                configured_provs = []
                for pid in list_providers():
                    prof = get_provider(pid)
                    if prof is not None and prof.resolve_api_key():
                        configured_provs.append(prof)

                live_lists = await asyncio.gather(
                    *(asyncio.to_thread(self._fetch_live_models, prof, refresh) for prof in configured_provs),
                    return_exceptions=True,
                )
                for prof, live in zip(configured_provs, live_lists):
                    mids: list[str] = list(prof.models.keys())
                    seen_mids = set(mids)
                    if isinstance(live, list):
                        for mid in live:
                            if mid not in seen_mids:
                                seen_mids.add(mid)
                                mids.append(mid)
                    for mid in mids:
                        full_spec = f"{prof.id}:{mid}"
                        if full_spec in seen_specs:
                            continue
                        seen_specs.add(full_spec)
                        if q and q not in full_spec.lower() and q not in prof.name.lower():
                            continue
                        models_out.append(
                            {
                                "provider": prof.id,
                                "provider_name": prof.name,
                                "model_id": mid,
                                "model": full_spec,
                                "context_window": resolve_context_window(prof.id, mid),
                                "active": full_spec == active_spec,
                            }
                        )
                if active_spec and active_spec not in seen_specs and ":" in active_spec:
                    apid, amid = active_spec.split(":", 1)
                    if not q or q in active_spec.lower():
                        aprof = get_provider(apid)
                        models_out.insert(
                            0,
                            {
                                "provider": apid,
                                "provider_name": aprof.name if aprof else apid,
                                "model_id": amid,
                                "model": active_spec,
                                "context_window": resolve_context_window(apid, amid),
                                "active": True,
                            },
                        )
                await self._send_json(
                    writer,
                    "200 OK",
                    {"total": len(models_out), "models": models_out, "active": active_spec},
                )
                return

            if method == "GET" and path.startswith("/providers/"):
                from ..providers.catalog import get_provider

                pid = path[len("/providers/") :]
                prof = get_provider(pid)
                if prof is None:
                    await self._send_json(writer, "404 Not Found", {"error": f"Unknown provider: {pid}"})
                    return
                has_key = bool(prof.resolve_api_key())
                refresh = query.get("refresh", ["0"])[0] == "1"
                merged_models: list[str] = list(prof.models.keys())
                seen_m = set(merged_models)
                if has_key:
                    live = await asyncio.to_thread(self._fetch_live_models, prof, refresh)
                    for mid in live:
                        if mid not in seen_m:
                            seen_m.add(mid)
                            merged_models.append(mid)
                active_spec = str(self.default_agent.model) if self.default_agent is not None else ""
                if active_spec.startswith(f"{prof.id}:"):
                    amid = active_spec.split(":", 1)[1]
                    if amid not in seen_m:
                        merged_models.insert(0, amid)
                await self._send_json(
                    writer,
                    "200 OK",
                    {
                        "id": prof.id,
                        "name": prof.name,
                        "base_url": prof.base_url,
                        "env": list(prof.env),
                        "transport": prof.transport,
                        "has_api_key": has_key,
                        "total_models": len(merged_models),
                        "models": merged_models,
                    },
                )
                return

            if method == "GET" and path == "/sessions":
                await self._send_json(writer, "200 OK", {"sessions": self.runtime.list_sessions()})
                return

            if method == "GET" and path == "/sessions/search":
                q = query.get("q", [""])[0]
                hits = (
                    self.runtime.memory.search_sessions(q)
                    if self.runtime.memory is not None and q
                    else []
                )
                await self._send_json(writer, "200 OK", {"query": q, "hits": hits})
                return

            if method == "GET" and path.startswith("/sessions/") and path.endswith("/history"):
                sid = path[len("/sessions/") : -len("/history")]
                msgs = (
                    [m.to_dict() for m in self.runtime.memory.recent_session_messages(session_id=sid, limit=100)]
                    if self.runtime.memory is not None
                    else []
                )
                events = (
                    self.runtime.memory.session_events(session_id=sid, limit=500)
                    if self.runtime.memory is not None
                    else []
                )
                pol = self.runtime.get_permission_policy(sid).to_dict()
                await self._send_json(
                    writer,
                    "200 OK",
                    {"session_id": sid, "permission": pol, "messages": msgs, "events": events},
                )
                return

            if method == "POST" and path.startswith("/sessions/") and path.endswith("/revert"):
                sid = path[len("/sessions/") : -len("/revert")]
                payload = json.loads(body.decode("utf-8")) if body else {}
                idx = int(payload.get("user_turn_index", -1))
                try:
                    info = await self.runtime.revert_session(sid, idx)
                except (IndexError, RuntimeError) as exc:
                    await self._send_json(writer, "400 Bad Request", {"error": str(exc)})
                    return
                await self._send_json(writer, "200 OK", info)
                return

            if method == "POST" and path.startswith("/sessions/") and path.endswith("/inject-skill"):
                sid = path[len("/sessions/") : -len("/inject-skill")]
                payload = json.loads(body.decode("utf-8")) if body else {}
                name = str(payload.get("name", "skill")).strip()
                content = str(payload.get("content", ""))
                if not content:
                    await self._send_json(writer, "400 Bad Request", {"error": "content is required"})
                    return
                item = self.runtime.inject_skill(sid, name, content)
                await self._send_json(writer, "200 OK", {"ok": True, "session_id": sid, "skill": item["name"]})
                return

            if method == "POST" and path.startswith("/sessions/") and path.endswith("/steer"):
                sid = path[len("/sessions/") : -len("/steer")]
                payload = json.loads(body.decode("utf-8")) if body else {}
                msg = str(payload.get("message", "")).strip()
                if not msg:
                    await self._send_json(writer, "400 Bad Request", {"error": "message is required"})
                    return
                res = self.runtime.steer_session(sid, msg)
                await self._send_json(writer, "200 OK", res)
                return

            if method == "POST" and path.startswith("/sessions/") and path.endswith("/permission"):
                sid = path[len("/sessions/") : -len("/permission")]
                payload = json.loads(body.decode("utf-8")) if body else {}
                mode = str(payload.get("mode", ""))
                try:
                    pol = await self.runtime.set_permission_mode(sid, mode)
                except ValueError as exc:
                    await self._send_json(writer, "400 Bad Request", {"error": str(exc)})
                    return
                await self._send_json(writer, "200 OK", {"session_id": sid, "permission": pol.to_dict()})
                return

            if method == "GET" and path == "/commands":
                from ..core.commands import COMMAND_CATALOG

                await self._send_json(writer, "200 OK", {"commands": list(COMMAND_CATALOG)})
                return

            if method == "POST" and path == "/commands/run":
                from ..core.commands import execute_slash_command

                payload = json.loads(body.decode("utf-8")) if body else {}
                cmd_str = str(payload.get("command") or "").strip()
                sid = str(payload.get("session_id") or "default")
                res = await execute_slash_command(cmd_str, runtime=self.runtime, session_id=sid, agent=self.default_agent)
                status = "200 OK" if res.get("ok") else "400 Bad Request"
                await self._send_json(writer, status, res)
                return

            if method == "POST" and path == "/questions/answer":
                from ..tools.interaction import resolve_pending_question

                payload = json.loads(body.decode("utf-8")) if body else {}
                qid = str(payload.get("question_id") or "").strip()
                if not qid:
                    await self._send_json(writer, "400 Bad Request", {"error": "question_id required"})
                    return
                ans: dict[str, Any] = {
                    "selected": [str(x) for x in (payload.get("selected") or []) if str(x).strip()],
                    "custom": str(payload.get("custom") or "").strip(),
                    "skipped": bool(payload.get("skipped", False)),
                }
                ok = resolve_pending_question(qid, ans)
                await self._send_json(writer, "200 OK", {"ok": ok, "question_id": qid})
                return

            if method == "POST" and path.startswith("/runs/") and path.endswith("/cancel"):
                from ..tools.interaction import cancel_pending_questions_for_run

                run_id = path[len("/runs/") : -len("/cancel")]
                cancel_pending_questions_for_run(run_id)
                cancelled = self.runtime.cancel(run_id)
                await self._send_json(writer, "200 OK", {"run_id": run_id, "cancelled": cancelled})
                return

            if method == "GET" and path == "/events":
                last_id = 0
                hdr_id = headers.get("last-event-id")
                if hdr_id and hdr_id.isdigit():
                    last_id = int(hdr_id)
                elif "since" in query and query["since"][0].isdigit():
                    last_id = int(query["since"][0])
                run_id = query["run_id"][0] if "run_id" in query else None

                await self._write_sse_headers(writer)
                async for ev in self.runtime.event_bus.stream_events(run_id=run_id, last_event_id=last_id):
                    writer.write(encode_sse(ev))
                    await writer.drain()
                return

            if method == "POST" and path == "/runs/stream":
                payload = json.loads(body.decode("utf-8")) if body else {}
                prompt = str(payload.get("prompt", ""))
                session_id = payload.get("session_id")
                agent_id = payload.get("agent_id")
                agent = self.runtime._agents.get(agent_id) if agent_id else None
                agent = agent or self.default_agent
                if agent is None:
                    await self._send_json(writer, "400 Bad Request", {"error": "No agent attached"})
                    return

                parsed_images: list[Any] = []
                raw_images = payload.get("images") or []
                if raw_images:
                    import base64
                    import pathlib
                    from ..perception.mirage import ImageInput

                    for item in raw_images:
                        if isinstance(item, str):
                            p = pathlib.Path(item)
                            if p.is_file():
                                parsed_images.append(ImageInput.from_path(p))
                        elif isinstance(item, dict):
                            if item.get("path"):
                                p = pathlib.Path(str(item["path"]))
                                if p.is_file():
                                    parsed_images.append(ImageInput.from_path(p))
                            elif item.get("data_base64"):
                                raw_b = base64.b64decode(str(item["data_base64"]))
                                parsed_images.append(
                                    ImageInput(
                                        data=raw_b,
                                        mime_type=str(item.get("mime_type", "")),
                                        filename=str(item.get("filename", "")),
                                    )
                                )

                continue_run = bool(payload.get("continue_run", False))
                run_id = payload.get("run_id") or new_id("run")
                await self._write_sse_headers(writer)
                async for ev in self.runtime.stream(
                    agent,
                    prompt,
                    session_id=session_id,
                    run_id=run_id,
                    images=parsed_images or None,
                    continue_run=continue_run,
                ):
                    writer.write(encode_sse(ev))
                    await writer.drain()
                return

            # Live hot-plugged routes registered via runtime.register_route(method, path, handler)
            custom_handler = self.runtime._custom_routes.get((method.upper(), path))
            if custom_handler is not None:
                import inspect

                payload = json.loads(body.decode("utf-8")) if body else {}
                res = custom_handler(payload, query)
                if inspect.isawaitable(res):
                    res = await res
                await self._send_json(writer, "200 OK", res if isinstance(res, dict) else {"result": res})
                return

            await self._send_json(writer, "404 Not Found", {"error": f"Unknown route: {method} {path}"})
        except (ConnectionResetError, BrokenPipeError, asyncio.CancelledError, TimeoutError):
            pass
        finally:
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass
