# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/streaming/routes/sessions.py - Session lifecycle, management, thinking, recap, and steering routes.

from __future__ import annotations

import asyncio
import json
from typing import Any
from urllib.parse import unquote

from ...core.types import StreamEvent


async def handle_session_routes(
    server: Any,
    method: str,
    path: str,
    query: dict[str, list[str]],
    headers: dict[str, str],
    body: bytes,
    reader: asyncio.StreamReader,
    writer: asyncio.StreamWriter,
) -> bool:
    if path != "/sessions" and not path.startswith("/sessions/"):
        return False

    if method == "GET" and path == "/sessions":
        await server._send_json(writer, "200 OK", {"sessions": server.runtime.list_sessions(limit=200)})
        return True

    if method == "GET" and path == "/sessions/search":
        q = query.get("q", [""])[0]
        hits = (
            server.runtime.memory.search_sessions(q)
            if server.runtime.memory is not None and q
            else []
        )
        await server._send_json(writer, "200 OK", {"query": q, "hits": hits})
        return True

    if method == "POST" and path.endswith("/thinking"):
        from ...providers.transports import resolve_model_efforts

        sid = unquote(path[len("/sessions/") : -len("/thinking")]).strip("/")
        payload = json.loads(body.decode("utf-8")) if body else {}
        depth = str(payload.get("depth", "high")).lower()
        if depth not in ("off", "low", "medium", "high", "xhigh", "max"):
            await server._send_json(writer, "400 Bad Request", {"error": "depth must be off|low|medium|high|xhigh|max"})
            return True
        active_spec = server.runtime.get_active_model_override(sid) or (
            str(server.default_agent.model) if server.default_agent is not None else ""
        )
        efforts_t, default_eff = resolve_model_efforts(active_spec)
        if depth not in efforts_t:
            depth = default_eff
        if not hasattr(server.runtime, "_thinking_depths"):
            server.runtime._thinking_depths = {}
        server.runtime._thinking_depths[sid] = depth
        await server._send_json(
            writer,
            "200 OK",
            {
                "session_id": sid,
                "thinking_depth": depth,
                "supported_efforts": list(efforts_t),
                "default_effort": default_eff,
            },
        )
        return True

    if method == "POST" and path.endswith("/recap"):
        sid = unquote(path[len("/sessions/") : -len("/recap")]).strip("/")
        if not sid:
            await server._send_json(writer, "400 Bad Request", {"error": "session_id is required"})
            return True
        payload = json.loads(body.decode("utf-8")) if body else {}
        force_recap = bool(payload.get("force", False))
        if not force_recap and not getattr(server, "recaps_enabled", True):
            await server._send_json(writer, "200 OK", {"ok": True, "recap": None, "disabled": True})
            return True
        msgs = server.runtime.memory.recent_session_messages(session_id=sid, limit=30) if server.runtime.memory is not None else []
        from ...services.recap import generate_away_summary
        from ...services.session_memory import session_memory_path

        mem_text: str | None = None
        storage_path = getattr(server.runtime, "_storage_path", None)
        if storage_path is not None:
            sm_file = session_memory_path(storage_path, sid)
            if sm_file.is_file():
                try:
                    raw_mem = sm_file.read_text(encoding="utf-8").strip()
                    if raw_mem:
                        mem_text = raw_mem[:6000]
                except OSError:
                    pass

        model_spec = server.runtime.get_active_model_override(sid) or (
            server.default_agent.model if server.default_agent is not None else "mock:default"
        )
        provider = server.runtime._resolve_provider(model_spec)
        text = await generate_away_summary(provider, msgs, memory=mem_text)
        if text:
            await server.runtime.event_bus.emit(
                StreamEvent(
                    type="system.recap",
                    run_id=f"recap_{sid}",
                    agent_id="system",
                    session_id=sid,
                    data={"recap": text},
                    durable=True,
                )
            )
        await server._send_json(writer, "200 OK", {"ok": True, "recap": text})
        return True

    if method == "POST" and path.endswith("/suggest"):
        sid = unquote(path[len("/sessions/") : -len("/suggest")]).strip("/")
        if not sid:
            await server._send_json(writer, "400 Bad Request", {"error": "session_id is required"})
            return True
        msgs = server.runtime.memory.recent_session_messages(session_id=sid, limit=12) if server.runtime.memory is not None else []
        from ...core.prompt_suggestion import generate_prompt_suggestion

        model_spec = server.runtime.get_active_model_override(sid) or (
            server.default_agent.model if server.default_agent is not None else "mock:default"
        )
        provider = server.runtime._resolve_provider(model_spec)
        suggestion = await generate_prompt_suggestion(provider, msgs)
        await server._send_json(writer, "200 OK", {"ok": True, "suggestion": suggestion})
        return True

    if method == "POST" and path.endswith("/btw"):
        from ...context.side_question import run_side_question

        sid = unquote(path[len("/sessions/") : -len("/btw")]).strip("/")
        payload = json.loads(body.decode("utf-8")) if body else {}
        question = str(payload.get("question") or "").strip()
        if not question:
            await server._send_json(writer, "400 Bad Request", {"error": "question is required"})
            return True
        mem_mgr = getattr(server.runtime, "_memory_manager", None) or server.runtime.memory
        history = mem_mgr.recent_session_messages(session_id=sid, limit=40) if mem_mgr is not None else []
        model_spec = server.runtime.get_active_model_override(sid)
        prov = (
            server.runtime._resolve_provider(model_spec)
            if model_spec
            else (server.default_agent.model if server.default_agent is not None else None)
        )
        if prov is None:
            await server._send_json(writer, "400 Bad Request", {"error": "No model configured"})
            return True
        res = await run_side_question(prov, history, question)
        await server._send_json(writer, "200 OK", {"ok": True, "ephemeral": True, "question": res.question, "response": res.response})
        return True

    if method == "POST" and path.endswith("/rename"):
        sid = unquote(path[len("/sessions/") : -len("/rename")]).strip("/")
        payload = json.loads(body.decode("utf-8")) if body else {}
        title = str(payload.get("title") or payload.get("summary") or "").strip()
        if not title:
            await server._send_json(writer, "400 Bad Request", {"error": "title is required"})
            return True
        if server.runtime.memory is None:
            await server._send_json(writer, "400 Bad Request", {"error": "memory store unavailable"})
            return True
        rec = server.runtime.memory.update_session(session_id=sid, summary=title)
        await server._send_json(writer, "200 OK", {"ok": True, "session": rec})
        return True

    if method == "POST" and path.endswith("/pin"):
        sid = unquote(path[len("/sessions/") : -len("/pin")]).strip("/")
        payload = json.loads(body.decode("utf-8")) if body else {}
        pinned = bool(payload.get("pinned", True))
        if server.runtime.memory is None:
            await server._send_json(writer, "400 Bad Request", {"error": "memory store unavailable"})
            return True
        rec = server.runtime.memory.update_session(session_id=sid, pinned=pinned)
        await server._send_json(writer, "200 OK", {"ok": True, "session": rec})
        return True

    if method == "POST" and path.endswith("/archive"):
        sid = unquote(path[len("/sessions/") : -len("/archive")]).strip("/")
        payload = json.loads(body.decode("utf-8")) if body else {}
        archived = bool(payload.get("archived", True))
        if server.runtime.memory is None:
            await server._send_json(writer, "400 Bad Request", {"error": "memory store unavailable"})
            return True
        rec = server.runtime.memory.update_session(session_id=sid, archived=archived)
        await server._send_json(writer, "200 OK", {"ok": True, "session": rec})
        return True

    if method == "POST" and path.endswith("/fork"):
        sid = unquote(path[len("/sessions/") : -len("/fork")]).strip("/")
        if server.runtime.memory is None:
            await server._send_json(writer, "400 Bad Request", {"error": "memory store unavailable"})
            return True
        try:
            new_sid = server.runtime.memory.fork_session(src_session_id=sid)
        except KeyError as exc:
            await server._send_json(writer, "404 Not Found", {"error": str(exc)})
            return True
        src_title = server.runtime.memory.get_session_summary(session_id=sid) or sid
        fork_title = f"{src_title} (fork)"[:160]
        server.runtime.memory.set_session_summary(session_id=new_sid, summary=fork_title)
        await server._send_json(writer, "200 OK", {"ok": True, "session_id": new_sid, "title": fork_title})
        return True

    if method == "GET" and path.endswith("/export"):
        sid = unquote(path[len("/sessions/") : -len("/export")]).strip("/")
        md = (
            server.runtime.memory.export_session_markdown(session_id=sid)
            if server.runtime.memory is not None
            else ""
        )
        await server._send_json(writer, "200 OK", {"ok": True, "session_id": sid, "markdown": md})
        return True

    if (method == "POST" and path.endswith("/delete")) or (
        method == "DELETE" and path.count("/") == 2
    ):
        sid = (
            unquote(path[len("/sessions/") : -len("/delete")]).strip("/")
            if path.endswith("/delete")
            else unquote(path[len("/sessions/") :]).strip("/")
        )
        if server.runtime.memory is None:
            await server._send_json(writer, "400 Bad Request", {"error": "memory store unavailable"})
            return True
        deleted = server.runtime.memory.delete_session(session_id=sid)
        await server._send_json(writer, "200 OK", {"ok": True, "session_id": sid, "deleted": deleted})
        return True

    if method == "GET" and path.endswith("/history"):
        sid = unquote(path[len("/sessions/") : -len("/history")]).strip("/")
        msgs = (
            [m.to_dict() for m in server.runtime.memory.recent_session_messages(session_id=sid, limit=100)]
            if server.runtime.memory is not None
            else []
        )
        raw_events = (
            server.runtime.memory.session_events(session_id=sid, limit=10000)
            if server.runtime.memory is not None
            else []
        )
        # Keep full long-horizon history fast by trimming oversized file-content blobs in tool.call args
        # while preserving paths, commands, patterns, and other structured metadata intact.
        events = []
        for ev in raw_events:
            if ev.get("type") == "tool.call" and isinstance(ev.get("data"), dict):
                d = ev["data"]
                raw_args = d.get("args")
                if isinstance(raw_args, dict):
                    slim_args = {
                        k: (v[:400] + "…" if isinstance(v, str) and len(v) > 400 and k in ("content", "script", "patch", "replacement", "target") else v)
                        for k, v in raw_args.items()
                    }
                    ev = {**ev, "data": {**d, "args": slim_args}}
            events.append(ev)
        pol = server.runtime.get_permission_policy(sid).to_dict()
        active_run_id = server.runtime._active_session_runs.get(sid)
        last_seq = server.runtime.event_bus.last_seq
        session_model = server.runtime.get_active_model_override(sid) or ""
        if not session_model:
            for ev in reversed(events):
                etype = ev.get("type")
                d = ev.get("data") or {}
                if etype in ("model.selection", "run.start") and d.get("model"):
                    session_model = str(d["model"])
                    break
        await server._send_json(
            writer,
            "200 OK",
            {
                "session_id": sid,
                "model": session_model,
                "permission": pol,
                "messages": msgs,
                "events": events,
                "active_run_id": active_run_id,
                "last_event_seq": last_seq,
            },
        )
        return True

    if method == "DELETE" and path.endswith("/todos"):
        sid = unquote(path[len("/sessions/") : -len("/todos")]).strip("/")
        if server.runtime.todos is not None:
            server.runtime.todos.clear(sid)

        await server.runtime.event_bus.emit(
            StreamEvent(
                type="todo.updated",
                run_id="ui-dismiss",
                agent_id="ui",
                session_id=sid,
                data={"todos": []},
                durable=True,
            )
        )
        await server._send_json(writer, "200 OK", {"ok": True, "session_id": sid, "todos": []})
        return True

    if method == "POST" and path.endswith("/revert"):
        sid = unquote(path[len("/sessions/") : -len("/revert")]).strip("/")
        payload = json.loads(body.decode("utf-8")) if body else {}
        idx = int(payload.get("user_turn_index", -1))
        try:
            info = await server.runtime.revert_session(sid, idx)
        except (IndexError, RuntimeError) as exc:
            await server._send_json(writer, "400 Bad Request", {"error": str(exc)})
            return True
        await server._send_json(writer, "200 OK", info)
        return True

    if method == "POST" and path.endswith("/inject-skill"):
        sid = unquote(path[len("/sessions/") : -len("/inject-skill")]).strip("/")
        payload = json.loads(body.decode("utf-8")) if body else {}
        name = str(payload.get("name", "skill")).strip()
        content = str(payload.get("content", ""))
        if not content:
            await server._send_json(writer, "400 Bad Request", {"error": "content is required"})
            return True
        item = server.runtime.inject_skill(sid, name, content)
        await server._send_json(writer, "200 OK", {"ok": True, "session_id": sid, "skill": item["name"]})
        return True

    if (method == "POST" and path.endswith("/steer/cancel")) or (method == "DELETE" and path.endswith("/steer")):
        sid = (
            unquote(path[len("/sessions/") : -len("/steer/cancel")]).strip("/")
            if path.endswith("/steer/cancel")
            else unquote(path[len("/sessions/") : -len("/steer")]).strip("/")
        )
        res = server.runtime.cancel_steer(sid)
        await server._send_json(writer, "200 OK", res)
        return True

    if method == "POST" and path.endswith("/cancel"):
        sid = unquote(path[len("/sessions/") : -len("/cancel")]).strip("/")
        cancelled = server.runtime.cancel_session(sid)
        await server._send_json(writer, "200 OK", {"session_id": sid, "cancelled": cancelled})
        return True

    if method == "POST" and path.endswith("/steer"):
        sid = unquote(path[len("/sessions/") : -len("/steer")]).strip("/")
        payload = json.loads(body.decode("utf-8")) if body else {}
        msg = str(payload.get("message", "")).strip()
        force = bool(payload.get("force", True))
        if not msg and not force:
            await server._send_json(writer, "400 Bad Request", {"error": "message is required"})
            return True
        res = server.runtime.steer_session(sid, msg, force=force)
        await server._send_json(writer, "200 OK", res)
        return True

    if method == "POST" and path.endswith("/permission"):
        sid = unquote(path[len("/sessions/") : -len("/permission")]).strip("/")
        payload = json.loads(body.decode("utf-8")) if body else {}
        mode = str(payload.get("mode", ""))
        try:
            pol = await server.runtime.set_permission_mode(sid, mode)
        except ValueError as exc:
            await server._send_json(writer, "400 Bad Request", {"error": str(exc)})
            return True
        await server._send_json(writer, "200 OK", {"session_id": sid, "permission": pol.to_dict()})
        return True

    return False
