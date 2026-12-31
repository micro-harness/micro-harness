# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/streaming/server.py - Zero-dependency asyncio HTTP SSE server for Web UI and TUI backends.

"""Zero-dependency asyncio HTTP SSE server for Web UI and TUI backends. Supports:
- `GET  /health` -> readiness JSON
- `GET  /events` -> live SSE event feed with `Last-Event-ID` replay
- `POST /runs/stream` -> start an agent run and stream its SSE frames
- `POST /runs/{run_id}/cancel` -> cancel an active run
"""

from __future__ import annotations

import asyncio
import base64
import contextvars
import json
import mimetypes
import pathlib
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

from ..core.agent import Agent
from ..core.runtime import Runtime
from ..core.types import StreamEvent, new_id
from .protocol import encode_sse
from .routes import (
    handle_browser_routes,
    handle_connector_routes,
    handle_file_routes,
    handle_provider_routes,
    handle_session_routes,
    handle_static_routes,
    handle_update_routes,
    resolve_web_dist_dir,
)

_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1", "[::1]"})
_CURRENT_ORIGIN: contextvars.ContextVar[str] = contextvars.ContextVar("_CURRENT_ORIGIN", default="")


def _extract_hostname(raw_host: str) -> str:
    h = (raw_host or "").strip().lower()
    if not h:
        return ""
    if h.startswith("["):
        end = h.find("]")
        return h[: end + 1] if end != -1 else h
    return h.split(":", 1)[0]


def _is_local_host(host_hdr: str) -> bool:
    if not host_hdr:
        return True
    return _extract_hostname(host_hdr) in _LOOPBACK_HOSTS


def _is_local_origin(origin_hdr: str) -> bool:
    if not origin_hdr:
        return True
    try:
        parsed = urlsplit(origin_hdr.strip())
    except Exception:
        return False
    if parsed.scheme not in ("http", "https"):
        return False
    return _extract_hostname(parsed.netloc) in _LOOPBACK_HOSTS


class SSEServer:
    """Lightweight stdlib asyncio HTTP/1.1 SSE server bound to a Runtime."""

    def __init__(
        self,
        runtime: Runtime,
        *,
        host: str = "127.0.0.1",
        port: int = 8765,
        default_agent: Agent | None = None,
        web_dist: str | pathlib.Path | None = None,
        restart_argv: list[str] | None = None,
        recaps_enabled: bool = True,
    ) -> None:
        self.runtime = runtime
        self.host = host
        self.port = port
        self.default_agent = default_agent
        self.web_dist = resolve_web_dist_dir(web_dist)
        self.restart_argv = list(restart_argv) if restart_argv else None
        self.recaps_enabled = bool(recaps_enabled)
        self._server: asyncio.AbstractServer | None = None
        self._live_models_cache: dict[str, tuple[float, list[str]]] = {}
        self._attach_approval_hook()

    def _attach_approval_hook(self) -> None:
        """Attach interactive approval gate for connector `ask`/`deny` tools and `exec` under non-full-access."""
        if getattr(self.runtime, "_approval_hook_attached", False):
            return
        self.runtime._approval_hook_attached = True

        async def _approval_hook(call: Any, nxt: Any) -> Any:
            from ..core.types import StreamEvent, ToolResult
            from ..extensibility.connectors import ConnectorStore
            from ..security.approval import wait_for_approval
            from ..security.permissions import PermissionMode

            tool_name = str(getattr(call, "name", "") or "")
            spec = self.runtime.tools.get(tool_name) if hasattr(self.runtime, "tools") else None
            access = str(getattr(spec, "access", "read") or "read")
            active_runs = getattr(self.runtime, "_active_runs", {}) or {}
            sid = ""
            rid = ""
            for _r_id, _r_info in active_runs.items():
                if isinstance(_r_info, dict) and _r_info.get("session_id"):
                    rid = str(_r_id)
                    sid = str(_r_info["session_id"])
                    break

            needs_approval = False
            # 1. Check connector per-tool permissions (`allow` / `ask` / `deny`)
            if tool_name.startswith("mcp_"):
                store = ConnectorStore(storage_dir=getattr(self.runtime, "_storage_path", None))
                for c in store.list_connectors():
                    perms = c.get("permissions") or {}
                    for k, mode in perms.items():
                        if tool_name == k or tool_name.endswith(f"_{k}"):
                            if mode == "deny":
                                return ToolResult(
                                    call_id=call.id,
                                    name=tool_name,
                                    content="",
                                    ok=False,
                                    error=f"APPROVAL_DENIED: {tool_name!r} is set to 'deny' in connector permissions.",
                                )
                            if mode == "ask":
                                needs_approval = True
                            break

            # 2. Check session permission mode for `exec` tools when not full-access
            if not needs_approval and access == "exec" and sid:
                policy = self.runtime.get_permission_policy(sid)
                if policy.mode != PermissionMode.FULL_ACCESS:
                    needs_approval = True

            if not needs_approval:
                return await nxt(call)

            await self.runtime.event_bus.emit(
                StreamEvent(
                    type="approval.requested",
                    run_id=rid,
                    agent_id="",
                    session_id=sid,
                    data={
                        "call_id": call.id,
                        "tool": tool_name,
                        "access": access,
                        "args": getattr(call, "arguments", {}) or {},
                    },
                    durable=True,
                )
            )
            approved = await wait_for_approval(call.id, timeout_s=300.0)
            await self.runtime.event_bus.emit(
                StreamEvent(
                    type="approval.resolved",
                    run_id=rid,
                    agent_id="",
                    session_id=sid,
                    data={"call_id": call.id, "tool": tool_name, "approved": bool(approved)},
                    durable=True,
                )
            )
            if not approved:
                return ToolResult(
                    call_id=call.id,
                    name=tool_name,
                    content="",
                    ok=False,
                    error=f"APPROVAL_DENIED: user rejected {tool_name!r}.",
                )
            return await nxt(call)

        self.runtime.plugins.hook("tools/execute", _approval_hook, priority=88)

    def _get_oauth_manager(self) -> Any:
        existing = getattr(self.runtime, "_oauth_mgr", None)
        if existing is not None:
            self._oauth_mgr = existing
            return existing
        if getattr(self, "_oauth_mgr", None) is None:
            from ..providers.oauth import OAuthProviderManager

            self._oauth_mgr = OAuthProviderManager(getattr(self.runtime, "_storage_path", None))
            self.runtime._oauth_mgr = self._oauth_mgr
        return self._oauth_mgr

    def _get_custom_store(self) -> Any:
        if getattr(self, "_custom_store", None) is None:
            from ..providers.oauth import CustomProviderStore

            self._custom_store = CustomProviderStore(getattr(self.runtime, "_storage_path", None))
        return self._custom_store

    def _resolve_env_path(self) -> pathlib.Path:
        from ..core.paths import default_env_path

        storage = getattr(self.runtime, "_storage_path", None)
        return default_env_path(pathlib.Path(storage) if storage is not None else None)

    def _persist_settings(self) -> None:
        from ..core.paths import ui_settings_path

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
                "recaps_enabled": bool(self.recaps_enabled),
                "permission_mode": str(self.runtime._default_permission_mode),
                "workspace_root": str(self.runtime._workspace_root),
            }
            ui_settings_path(storage).write_text(json.dumps(data, indent=2), encoding="utf-8")
        except OSError:
            pass

    def _fetch_live_models(self, prof: Any, refresh: bool = False, timeout: float = 4.0) -> list[str]:
        """Fetch live model IDs from OpenAI-compatible `{base_url}/models` or Codex `/models` with a 5-minute cache."""
        import os
        import time
        from urllib.request import Request, urlopen

        transport = getattr(prof, "transport", "")
        if transport == "openai_codex_responses":
            now = time.monotonic()
            cached = self._live_models_cache.get(prof.id)
            if not refresh and cached is not None and (now - cached[0]) < 300.0:
                return cached[1]
            from ..providers.catalog import record_context_window
            from ..providers.oauth import _discover_openai_codex_models_sync, _extract_chatgpt_account_id

            tok = prof.resolve_api_key()
            acct_id = os.environ.get("OPENAI_CHATGPT_ACCOUNT_ID") or _extract_chatgpt_account_id(tok)
            if not tok or not acct_id:
                return cached[1] if cached is not None else []
            discovered = _discover_openai_codex_models_sync(tok, acct_id)
            ids: list[str] = []
            for entry in discovered:
                mid = str(entry["id"])
                ids.append(mid)
                if entry.get("ctx"):
                    record_context_window(prof.id, mid, int(entry["ctx"]))
            if ids:
                self._live_models_cache[prof.id] = (now, ids)
                return ids
            return cached[1] if cached is not None else []

        if transport != "openai_compat":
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
        req_hdrs = {"Authorization": f"Bearer {api_key}", "Accept": "application/json"}
        if prof.id == "github_copilot":
            req_hdrs["Copilot-Integration-Id"] = "vscode-chat"
        req = Request(url, headers=req_hdrs)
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
        from ..tools.interaction import set_interactive_question_mode

        # Hydrate persisted OAuth providers (e.g. Qwen) and custom providers at boot
        self._get_oauth_manager()
        try:
            from ..providers.base import ModelSpec, ProviderProfile
            from ..providers.catalog import register_provider

            for cp in self._get_custom_store().list():
                register_provider(
                    ProviderProfile(
                        id=cp["id"],
                        name=cp.get("name") or cp["id"],
                        base_url=cp.get("base_url") or "",
                        env=tuple(cp.get("env") or ()),
                        transport="openai_compat",
                        models={m: ModelSpec(id=m, context_window=128_000, max_tokens=8_192) for m in cp.get("models") or ()},
                    )
                )
        except Exception:
            pass
        set_interactive_question_mode(True)
        self._server = await asyncio.start_server(self._handle_client, self.host, self.port)
        sock = self._server.sockets[0]
        addr, actual_port = sock.getsockname()[:2]
        self.port = int(actual_port)
        return str(addr), self.port

    async def stop(self) -> None:
        from ..tools.interaction import set_interactive_question_mode

        if self._server is not None:
            srv = self._server
            self._server = None
            srv.close()
            try:
                await asyncio.wait_for(srv.wait_closed(), timeout=0.4)
            except (TimeoutError, asyncio.TimeoutError, Exception):
                pass
        set_interactive_question_mode(False)

    async def _send_json(
        self,
        writer: asyncio.StreamWriter,
        status: str,
        body: dict[str, Any],
        *,
        origin: str = "",
    ) -> None:
        raw = json.dumps(body).encode("utf-8")
        eff_origin = origin or _CURRENT_ORIGIN.get()
        cors = f"Access-Control-Allow-Origin: {eff_origin}\r\nVary: Origin\r\n" if eff_origin and _is_local_origin(eff_origin) else ""
        headers = (
            f"HTTP/1.1 {status}\r\n"
            "Content-Type: application/json\r\n"
            f"Content-Length: {len(raw)}\r\n"
            f"{cors}"
            "Connection: close\r\n\r\n"
        ).encode("ascii")
        writer.write(headers + raw)
        await writer.drain()

    async def _write_sse_headers(self, writer: asyncio.StreamWriter, *, origin: str = "") -> None:
        eff_origin = origin or _CURRENT_ORIGIN.get()
        cors = f"Access-Control-Allow-Origin: {eff_origin}\r\nVary: Origin\r\n" if eff_origin and _is_local_origin(eff_origin) else ""
        headers = (
            "HTTP/1.1 200 OK\r\n"
            "Content-Type: text/event-stream; charset=utf-8\r\n"
            "Cache-Control: no-cache\r\n"
            "Connection: keep-alive\r\n"
            f"{cors}"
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

            # Localhost Origin & Host security guard (blocks cross-origin writes & DNS rebinding)
            origin_hdr = headers.get("origin", "")
            host_hdr = headers.get("host", "")
            if origin_hdr and not _is_local_origin(origin_hdr):
                await self._send_json(writer, "403 Forbidden", {"error": "Cross-origin request blocked"})
                return
            if self.host in _LOOPBACK_HOSTS and host_hdr and not _is_local_host(host_hdr):
                await self._send_json(writer, "403 Forbidden", {"error": "Invalid Host header"})
                return
            _CURRENT_ORIGIN.set(origin_hdr)
            if method == "OPTIONS":
                cors = f"Access-Control-Allow-Origin: {origin_hdr}\r\nVary: Origin\r\n" if origin_hdr else ""
                resp = (
                    "HTTP/1.1 204 No Content\r\n"
                    f"{cors}"
                    "Access-Control-Allow-Methods: GET, POST, DELETE, OPTIONS\r\n"
                    "Access-Control-Allow-Headers: Content-Type, Authorization, Last-Event-ID\r\n"
                    "Connection: close\r\n\r\n"
                ).encode("ascii")
                writer.write(resp)
                await writer.drain()
                return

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

            # Serve bundled Web UI static files (before bearer auth so browsers can load the SPA).
            if method in ("GET", "HEAD") and (
                path == "/"
                or path.startswith("/assets/")
                or path.startswith("/web/")
                or path in ("/index.html", "/logo-mark.svg", "/logo-mark.png", "/logo-mark.jpg", "/logo.svg", "/favicon.ico", "/manifest.webmanifest")
            ):
                if await handle_static_routes(self, method, path, writer):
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

            # Modular domain route handlers (/files/*, /browser/*, /providers* + /models, /sessions*, /update*)
            for _route_handler in (
                handle_file_routes,
                handle_browser_routes,
                handle_provider_routes,
                handle_session_routes,
            ):
                if await _route_handler(self, method, path, query, headers, body, reader, writer):
                    return

            if await handle_connector_routes(self, writer, method, path, query, body):
                return

            if await handle_update_routes(self, method, path, query, writer):
                return

            if method == "GET" and path == "/health":
                from .. import __version__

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
                        "version": __version__,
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
                from ..providers.transports import resolve_model_efforts

                from ..perception.mirage import get_mirage_status
                from ..services.tinyasr import check_tinyasr_update, is_tinyasr_installed

                tiny_installed = is_tinyasr_installed()
                fb_status = {**get_mirage_status(), "tinyasr": tiny_installed}
                tiny_upd, tiny_latest = check_tinyasr_update() if tiny_installed else (False, "")
                efforts_t, default_eff = resolve_model_efforts(model_spec)
                await self._send_json(
                    writer,
                    "200 OK",
                    {
                        "model": model_spec,
                        "provider": provider_id,
                        "model_id": model_id,
                        "context_window": resolve_context_window(provider_id, model_id),
                        "supported_efforts": list(efforts_t),
                        "default_effort": default_eff,
                        "mirage_enabled": self.runtime.mirage.enabled,
                        "mirage_installed": bool(fb_status["cactus"]),
                        "fallback_status": fb_status,
                        "tinyasr_update_available": tiny_upd,
                        "tinyasr_latest_tag": tiny_latest,
                        "time_context": self.runtime._time_context is not None,
                        "genui_enabled": bool(self.runtime._enable_genui),
                        "recaps_enabled": bool(self.recaps_enabled),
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
                if "recaps_enabled" in payload:
                    self.recaps_enabled = bool(payload["recaps_enabled"])
                if "permission_mode" in payload and payload["permission_mode"]:
                    from ..security.permissions import PermissionMode

                    try:
                        self.runtime._default_permission_mode = PermissionMode(str(payload["permission_mode"]).strip())
                    except ValueError:
                        pass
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
                    from ..providers.catalog import get_provider
                    from ..providers.oauth import upsert_dotenv_values

                    prof = get_provider(str(payload["provider"]))
                    if prof and prof.env:
                        upsert_dotenv_values(self._resolve_env_path(), {prof.env[0]: str(payload["api_key"]).strip()})
                        self._live_models_cache.clear()
                self._persist_settings()
                model_spec = str(self.default_agent.model) if self.default_agent is not None else ""
                provider_id, model_id = (model_spec.split(":", 1) if ":" in model_spec else ("", model_spec))
                from ..providers.catalog import resolve_context_window
                from ..providers.transports import resolve_model_efforts

                from ..perception.mirage import get_mirage_status
                from ..services.tinyasr import is_tinyasr_installed

                fb_status = {**get_mirage_status(), "tinyasr": is_tinyasr_installed()}
                efforts_t, default_eff = resolve_model_efforts(model_spec)
                await self._send_json(
                    writer,
                    "200 OK",
                    {
                        "ok": True,
                        "model": model_spec,
                        "provider": provider_id,
                        "model_id": model_id,
                        "context_window": resolve_context_window(provider_id, model_id),
                        "supported_efforts": list(efforts_t),
                        "default_effort": default_eff,
                        "mirage_enabled": self.runtime.mirage.enabled,
                        "mirage_installed": bool(fb_status["cactus"]),
                        "fallback_status": fb_status,
                        "time_context": self.runtime._time_context is not None,
                        "genui_enabled": bool(self.runtime._enable_genui),
                        "recaps_enabled": bool(self.recaps_enabled),
                        "permission_mode": str(self.runtime._default_permission_mode),
                    },
                )
                return

            if method == "POST" and path == "/mirage/install":
                import sys as _sys
                from ..perception.mirage import get_mirage_status
                from ..services.tinyasr import is_tinyasr_installed

                proc = await asyncio.create_subprocess_exec(
                    _sys.executable,
                    "-m",
                    "pip",
                    "install",
                    "-U",
                    "cactus-compute",
                    "pillow",
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.STDOUT,
                )
                out_b, _ = await proc.communicate()
                ok_all = proc.returncode == 0
                self.runtime.mirage.refresh_processor()
                fb_status = {**get_mirage_status(), "tinyasr": is_tinyasr_installed()}
                await self._send_json(
                    writer,
                    "200 OK" if ok_all else "500 Internal Server Error",
                    {
                        "ok": ok_all,
                        "mirage_installed": bool(fb_status["cactus"]),
                        "fallback_status": fb_status,
                        "log": out_b.decode("utf-8", errors="replace")[-1500:],
                    },
                )
                return

            if method == "POST" and path == "/tinyasr/install":
                import sys as _sys
                from ..perception.mirage import get_mirage_status
                from ..services.tinyasr import check_tinyasr_update, is_tinyasr_installed

                payload = json.loads(body.decode("utf-8")) if body else {}
                is_update = bool(payload.get("update", False))
                bin_dir = pathlib.Path.home() / ".cache" / "watch" / "tinyasr" / "bin"
                if is_update and bin_dir.is_dir():
                    for old_bin in bin_dir.iterdir():
                        if old_bin.is_file():
                            try:
                                old_bin.unlink()
                            except OSError:
                                pass

                watch_setup = pathlib.Path(__file__).resolve().parents[1] / "builtin_skills" / "watch" / "scripts" / "setup.py"
                if not watch_setup.is_file():
                    await self._send_json(writer, "404 Not Found", {"ok": False, "error": "watch setup.py not found"})
                    return
                proc2 = await asyncio.create_subprocess_exec(
                    _sys.executable,
                    str(watch_setup),
                    "--backend",
                    "tinyasr",
                    "--detail",
                    "balanced",
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.STDOUT,
                )
                out2_b, _ = await proc2.communicate()
                out2_txt = out2_b.decode("utf-8", errors="replace")[-1500:]
                ok_tiny = proc2.returncode == 0
                tiny_installed = is_tinyasr_installed()
                fb_status = {**get_mirage_status(), "tinyasr": tiny_installed}
                tiny_upd, tiny_latest = check_tinyasr_update() if tiny_installed else (False, "")
                if ok_tiny and tiny_latest:
                    try:
                        bin_dir.mkdir(parents=True, exist_ok=True)
                        (bin_dir / ".release_tag").write_text(tiny_latest, encoding="utf-8")
                        tiny_upd = False
                    except OSError:
                        pass
                await self._send_json(
                    writer,
                    "200 OK" if ok_tiny else "500 Internal Server Error",
                    {
                        "ok": ok_tiny,
                        "tinyasr_installed": bool(fb_status.get("tinyasr")),
                        "fallback_status": fb_status,
                        "tinyasr_update_available": tiny_upd,
                        "tinyasr_latest_tag": tiny_latest,
                        "error": "" if ok_tiny else (out2_txt.strip().splitlines()[-1] if out2_txt.strip() else "tinyasr setup failed"),
                        "log": out2_txt,
                    },
                )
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

            if method == "POST" and path == "/workspace/pick":
                import shutil
                import subprocess
                import sys

                payload = json.loads(body.decode("utf-8")) if body else {}
                initial = str(payload.get("initial_dir") or self.runtime._workspace_root or "").strip()
                auto_apply = bool(payload.get("auto_apply", True))

                def _pick_folder(init_dir: str) -> str:
                    # 1. Cross-platform stdlib tkinter in a clean subprocess (native modern Windows 11 File Explorer IFileOpenDialog)
                    tk_script = (
                        "import sys, tkinter as tk; from tkinter import filedialog; "
                        "r = tk.Tk(); r.withdraw(); "
                        "r.attributes('-topmost', True); r.update(); "
                        "p = filedialog.askdirectory(parent=r, initialdir=sys.argv[1] or None, "
                        "title='Select Workspace Folder — Micro Harness', mustexist=True); "
                        "r.destroy(); print(p or '')"
                    )
                    from ..core.subproc import win_no_window_kwargs

                    try:
                        res = subprocess.run(
                            [sys.executable, "-c", tk_script, init_dir],
                            capture_output=True,
                            text=True,
                            timeout=300,
                            **win_no_window_kwargs(),
                        )
                        if res.returncode == 0:
                            return (res.stdout or "").strip()
                    except Exception:
                        pass
                    # 2. macOS fallback
                    if sys.platform == "darwin" and shutil.which("osascript"):
                        res = subprocess.run(
                            ["osascript", "-e", 'POSIX path of (choose folder with prompt "Select Workspace Folder")'],
                            capture_output=True,
                            text=True,
                            timeout=300,
                        )
                        if res.returncode == 0:
                            return (res.stdout or "").strip()
                    # 3. Linux fallback
                    for cmd in (
                        ["zenity", "--file-selection", "--directory", "--title=Select Workspace Folder"],
                        ["kdialog", "--getexistingdirectory", init_dir or "."],
                    ):
                        if shutil.which(cmd[0]):
                            res = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
                            if res.returncode == 0:
                                return (res.stdout or "").strip()
                    return ""

                try:
                    picked = await asyncio.to_thread(_pick_folder, initial)
                except Exception as exc:
                    await self._send_json(writer, "500 Internal Server Error", {"error": str(exc)})
                    return

                if not picked:
                    await self._send_json(
                        writer,
                        "200 OK",
                        {
                            "ok": True,
                            "cancelled": True,
                            "workspace_root": str(self.runtime._workspace_root),
                            "recent": self.runtime.list_recent_workspaces(),
                        },
                    )
                    return

                if auto_apply:
                    try:
                        resolved = await self.runtime.set_workspace_root(picked)
                    except ValueError as exc:
                        await self._send_json(writer, "400 Bad Request", {"error": str(exc)})
                        return
                    self._persist_settings()
                    await self._send_json(
                        writer,
                        "200 OK",
                        {
                            "ok": True,
                            "cancelled": False,
                            "workspace_root": str(resolved),
                            "recent": self.runtime.list_recent_workspaces(),
                        },
                    )
                    return

                await self._send_json(
                    writer,
                    "200 OK",
                    {
                        "ok": True,
                        "cancelled": False,
                        "workspace_root": picked,
                        "recent": self.runtime.list_recent_workspaces(),
                    },
                )
                return

            if method == "GET" and path == "/workspace/browse":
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

            if method == "POST" and path.startswith("/subagents/") and path.endswith("/interrupt"):
                tid = path[len("/subagents/") : -len("/interrupt")].strip("/")
                delegators = getattr(self.runtime, "_delegators", {}) or {}
                interrupted = None
                for dlg in delegators.values():
                    if hasattr(dlg, "interrupt"):
                        res_h = dlg.interrupt(tid)
                        if res_h is not None:
                            interrupted = res_h.to_dict()
                            break
                if interrupted is None:
                    await self._send_json(writer, "404 Not Found", {"error": f"Unknown subagent: {tid}"})
                    return
                await self._send_json(writer, "200 OK", {"ok": True, "subagent": interrupted})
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
                    self.runtime._skill_reg_cache = None
                except Exception as exc:
                    await self._send_json(writer, "400 Bad Request", {"error": str(exc)})
                    return
                await self._send_json(writer, "200 OK", {"ok": True, "plugin": rec.to_dict()})
                return

            if method == "POST" and path == "/extensions/plugins/toggle":
                payload = json.loads(body.decode("utf-8")) if body else {}
                try:
                    rec = self.runtime.extensions.toggle_plugin(str(payload.get("name", "")), bool(payload.get("enabled", True)))
                    self.runtime._skill_reg_cache = None
                except KeyError as exc:
                    await self._send_json(writer, "404 Not Found", {"error": str(exc)})
                    return
                await self._send_json(writer, "200 OK", {"ok": True, "plugin": rec.to_dict()})
                return

            if method == "POST" and path == "/extensions/plugins/remove":
                payload = json.loads(body.decode("utf-8")) if body else {}
                try:
                    self.runtime.extensions.remove_plugin(str(payload.get("name", "")))
                    self.runtime._skill_reg_cache = None
                except KeyError as exc:
                    await self._send_json(writer, "404 Not Found", {"error": str(exc)})
                    return
                await self._send_json(writer, "200 OK", {"ok": True})
                return

            if method == "POST" and path == "/extensions/marketplaces/add":
                payload = json.loads(body.decode("utf-8")) if body else {}
                src = str(payload.get("source") or "").strip()
                if not src:
                    await self._send_json(writer, "400 Bad Request", {"error": "source is required"})
                    return
                try:
                    mrec = self.runtime.extensions.add_marketplace(src, name=str(payload.get("name") or ""))
                except Exception as exc:
                    await self._send_json(writer, "400 Bad Request", {"error": str(exc)})
                    return
                await self._send_json(writer, "200 OK", {"ok": True, "marketplace": mrec.to_dict()})
                return

            if method == "POST" and path == "/extensions/marketplaces/remove":
                payload = json.loads(body.decode("utf-8")) if body else {}
                try:
                    self.runtime.extensions.remove_marketplace(str(payload.get("name", "")))
                except KeyError as exc:
                    await self._send_json(writer, "404 Not Found", {"error": str(exc)})
                    return
                await self._send_json(writer, "200 OK", {"ok": True})
                return

            if method == "POST" and path == "/extensions/marketplaces/update":
                payload = json.loads(body.decode("utf-8")) if body else {}
                try:
                    updated = self.runtime.extensions.update_marketplace(str(payload.get("name") or ""))
                except Exception as exc:
                    await self._send_json(writer, "400 Bad Request", {"error": str(exc)})
                    return
                await self._send_json(writer, "200 OK", {"ok": True, "marketplaces": [m.to_dict() for m in updated]})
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

            if method == "GET" and path == "/commands":
                from ..core.commands import COMMAND_CATALOG

                cmds = [dict(c) for c in COMMAND_CATALOG]
                seen = {c["cmd"].lower() for c in cmds}
                if hasattr(self.runtime, "get_skill_registry"):
                    for sk in self.runtime.get_skill_registry().list():
                        scmd = f"/{sk.slash_name}"
                        if scmd.lower() not in seen:
                            seen.add(scmd.lower())
                            cmds.append({
                                "cmd": scmd,
                                "desc": sk.description or (f"Skill from {sk.plugin}" if sk.plugin else "Skill"),
                                "kind": "skill",
                                "plugin": sk.plugin,
                            })
                from ..extensibility.connectors import ConnectorStore

                cstore = ConnectorStore(storage_dir=getattr(self.runtime, "_storage_path", None))
                for c in cstore.list_connectors():
                    cid = str(c.get("id") or "").strip()
                    if not cid:
                        continue
                    ccmd = f"/{cid}"
                    if ccmd.lower() not in seen:
                        seen.add(ccmd.lower())
                        cmds.append({
                            "cmd": ccmd,
                            "desc": str(c.get("tagline") or f"Use {c.get('name', cid)} connector"),
                            "kind": "connector",
                        })
                await self._send_json(writer, "200 OK", {"commands": cmds})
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
                from ..core.types import StreamEvent
                from ..tools.interaction import (
                    format_answers_for_model,
                    pop_non_blocking_question,
                    resolve_pending_question,
                )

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
                if isinstance(payload.get("answers"), dict):
                    ans["answers"] = {
                        str(k): str(v) for k, v in payload["answers"].items() if str(k).strip() and str(v).strip()
                    }
                if isinstance(payload.get("annotations"), dict):
                    ans["annotations"] = payload["annotations"]
                secret_val = payload.get("secret_value")
                if isinstance(secret_val, str) and secret_val.strip():
                    key_name = str(payload.get("key_name") or "").strip()
                    raw_fp = str(payload.get("file_path") or "").strip()
                    fmt = str(payload.get("format") or "dotenv").strip().lower()
                    if not raw_fp:
                        await self._send_json(writer, "400 Bad Request", {"error": "file_path required for secret"})
                        return
                    target_fp = pathlib.Path(raw_fp).expanduser()
                    target_fp.parent.mkdir(parents=True, exist_ok=True)
                    clean_secret = secret_val.strip()
                    if fmt == "json":
                        existing_obj: dict[str, Any] = {}
                        if target_fp.is_file():
                            try:
                                parsed_j = json.loads(target_fp.read_text(encoding="utf-8"))
                                if isinstance(parsed_j, dict):
                                    existing_obj = parsed_j
                            except Exception:
                                existing_obj = {}
                        if key_name:
                            existing_obj[key_name] = clean_secret
                        target_fp.write_text(json.dumps(existing_obj, indent=2) + "\n", encoding="utf-8")
                    elif fmt == "raw":
                        target_fp.write_text(clean_secret + "\n", encoding="utf-8")
                    else:
                        from ..providers.oauth import upsert_dotenv_values

                        if not key_name:
                            await self._send_json(writer, "400 Bad Request", {"error": "key_name required for dotenv"})
                            return
                        upsert_dotenv_values(target_fp, {key_name: clean_secret})
                    ans = {
                        "saved": True,
                        "key_name": key_name,
                        "file_path": str(target_fp),
                        "format": fmt,
                        "custom": str(payload.get("custom") or "").strip(),
                        "skipped": False,
                    }
                ok = resolve_pending_question(qid, ans)
                steered = False
                if not ok:
                    nb = pop_non_blocking_question(qid)
                    if nb is not None:
                        ok = True
                        nb_qs = nb.get("questions") or []
                        nb_sid = str(nb.get("session_id") or "")
                        await self.runtime.event_bus.emit(
                            StreamEvent(
                                type="ui.question.settled",
                                run_id=str(nb.get("run_id") or ""),
                                agent_id=str(nb.get("agent_id") or ""),
                                session_id=nb_sid,
                                data={"question_id": qid, "questions": nb_qs, **ans},
                                durable=True,
                            )
                        )
                        steer_text = format_answers_for_model(nb_qs, ans)
                        if nb_sid and steer_text:
                            sr = self.runtime.steer_session(nb_sid, steer_text, force=True)
                            steered = bool(sr.get("active"))
                await self._send_json(writer, "200 OK", {"ok": ok, "question_id": qid, "steered": steered})
                return

            if method == "POST" and path == "/approvals/resolve":
                from ..security.approval import resolve_pending_approval

                payload = json.loads(body.decode("utf-8")) if body else {}
                cid = str(payload.get("call_id") or "").strip()
                if not cid:
                    await self._send_json(writer, "400 Bad Request", {"error": "call_id required"})
                    return
                approved = bool(payload.get("approved", False))
                ok = resolve_pending_approval(cid, approved)
                await self._send_json(writer, "200 OK", {"ok": ok, "call_id": cid, "approved": approved})
                return

            if method == "POST" and path.startswith("/runs/") and path.endswith("/cancel"):
                from ..security.approval import cancel_pending_approvals
                from ..tools.interaction import cancel_pending_questions_for_run

                run_id = path[len("/runs/") : -len("/cancel")]
                cancel_pending_questions_for_run(run_id)
                cancel_pending_approvals()
                cancelled = self.runtime.cancel(run_id)
                await self._send_json(writer, "200 OK", {"run_id": run_id, "cancelled": cancelled})
                return

            if method == "GET" and path == "/events":
                last_id = 0
                hdr_id = headers.get("last-event-id")
                if hdr_id and hdr_id.isdigit():
                    last_id = int(hdr_id)
                elif "since" in query:
                    raw_since = query["since"][0]
                    if raw_since == "latest":
                        last_id = self.runtime.event_bus.last_seq
                    elif raw_since.isdigit():
                        last_id = int(raw_since)
                run_id = query["run_id"][0] if "run_id" in query else None
                session_filter = query["session_id"][0] if "session_id" in query else None

                await self._write_sse_headers(writer)
                async for ev in self.runtime.event_bus.stream_events(run_id=run_id, last_event_id=last_id):
                    if session_filter and ev.session_id != session_filter:
                        continue
                    writer.write(encode_sse(ev))
                    await writer.drain()
                    if run_id and ev.run_id == run_id and ev.type in ("run.end", "error"):
                        break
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
                effective_model = self.runtime.get_active_model_override(session_id) or str(agent.model or "")
                if not effective_model.strip() or effective_model.strip() == "none":
                    await self._send_json(
                        writer,
                        "400 Bad Request",
                        {"error": "No model selected. Select a model first before sending a message."},
                    )
                    return

                parsed_images: list[Any] = []
                raw_images = payload.get("images") or []
                if raw_images:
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
                    detach_on_close=True,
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

            # Static Web UI SPA bundle (GET/HEAD for /, /assets/*, etc.)
            if await handle_static_routes(self, method, path, writer):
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
