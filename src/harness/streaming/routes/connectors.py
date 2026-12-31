# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/streaming/routes/connectors.py - /connectors and /plugins/create HTTP routes.

"""HTTP route handlers for Connectors & Plugins modal."""

from __future__ import annotations

import json
import pathlib
from typing import Any

from ...extensibility.connectors import (
    ConnectorStore,
    create_local_plugin,
    get_connector_oauth_status,
    start_connector_oauth,
)


async def handle_connector_routes(server: Any, writer: Any, method: str, path: str, query: dict[str, list[str]], body: bytes) -> bool:
    """Handle `/connectors*` and `/plugins/create`. Returns True if handled."""
    storage = getattr(server.runtime, "_storage_path", None)
    store = ConnectorStore(storage_dir=storage)

    if method == "GET" and path == "/connectors/inspect":
        kind = (query.get("kind", ["skill"])[0] or "skill").strip().lower()
        name = (query.get("name", [""])[0] or "").strip()
        rel_file = (query.get("file", [""])[0] or "").strip()
        root_dir: pathlib.Path | None = None
        meta_info: dict[str, Any] = {"name": name, "kind": kind, "description": "", "slash_name": "", "plugin": ""}

        if kind == "plugin":
            plug = server.runtime.extensions.plugins.get(name)
            if plug is None:
                await server._send_json(writer, "404 Not Found", {"error": f"Plugin {name!r} not found"})
                return True
            root_dir = pathlib.Path(plug.path).resolve()
            meta_info.update({
                "description": plug.format,
                "source": plug.source,
                "enabled": plug.enabled,
                "skills": list(plug.skills),
                "mcp_servers": list(plug.mcp_servers),
            })
        else:
            if hasattr(server.runtime, "get_skill_registry"):
                sk = server.runtime.get_skill_registry().get(name)
                if sk is None:
                    await server._send_json(writer, "404 Not Found", {"error": f"Skill {name!r} not found"})
                    return True
                sk_path = pathlib.Path(sk.path).resolve()
                root_dir = sk_path.parent
                meta_info.update({
                    "name": sk.name,
                    "slash_name": f"/{sk.slash_name}",
                    "description": sk.description,
                    "plugin": sk.plugin,
                    "entry_file": sk_path.name,
                })

        if root_dir is None or not root_dir.is_dir():
            await server._send_json(writer, "404 Not Found", {"error": "Directory not found"})
            return True

        skip = {".git", "node_modules", "__pycache__", ".venv"}
        files: list[str] = []
        for p in sorted(root_dir.rglob("*")):
            if any(part in skip for part in p.parts):
                continue
            if p.is_file():
                files.append(p.relative_to(root_dir).as_posix())
                if len(files) >= 400:
                    break

        chosen = rel_file if rel_file in files else (
            "README.md" if "README.md" in files else (
                "SKILL.md" if "SKILL.md" in files else (files[0] if files else "")
            )
        )
        content = ""
        if chosen:
            target = (root_dir / chosen).resolve()
            if target.is_relative_to(root_dir) and target.is_file():
                content = target.read_text(encoding="utf-8", errors="replace")[:200_000]

        await server._send_json(
            writer,
            "200 OK",
            {
                **meta_info,
                "root": str(root_dir),
                "files": files,
                "active_file": chosen,
                "content": content,
            },
        )
        return True

    if method == "GET" and path == "/connectors":
        ext_snap = server.runtime.extensions.snapshot()
        skills_data: list[dict[str, Any]] = []
        builtin_root = pathlib.Path(__file__).resolve().parents[2] / "builtin_skills"
        if hasattr(server.runtime, "get_skill_registry"):
            for sk in server.runtime.get_skill_registry().list():
                is_builtin = False
                try:
                    is_builtin = pathlib.Path(sk.path).resolve().is_relative_to(builtin_root.resolve())
                except Exception:
                    pass
                skills_data.append(
                    {
                        "name": sk.name,
                        "slash_name": f"/{sk.slash_name}",
                        "description": sk.description,
                        "plugin": sk.plugin,
                        "path": str(sk.path),
                        "source": "plugin" if sk.plugin else ("builtin" if is_builtin else "local"),
                    }
                )
        await server._send_json(
            writer,
            "200 OK",
            {
                "connectors": store.list_connectors(),
                "builtin_connectors": store.list_catalog(),
                "plugins": ext_snap.get("plugins", []),
                "mcps": ext_snap.get("mcps", []),
                "marketplaces": ext_snap.get("marketplaces", []),
                "skills": skills_data,
            },
        )
        return True

    if method == "GET" and path == "/connectors/detail":
        cid = (query.get("id", [""])[0] or "").strip()
        try:
            detail = store.get_detail(cid)
            await server._send_json(writer, "200 OK", detail)
        except KeyError as exc:
            await server._send_json(writer, "404 Not Found", {"error": str(exc)})
        return True

    if method == "POST" and path == "/connectors/permissions":
        payload = json.loads(body.decode("utf-8")) if body else {}
        try:
            detail = store.update_permissions(
                str(payload.get("id") or ""),
                dict(payload.get("permissions") or {}),
            )
            await server._send_json(writer, "200 OK", detail)
        except Exception as exc:
            await server._send_json(writer, "400 Bad Request", {"error": str(exc)})
        return True

    if method == "POST" and path in ("/connectors/connect", "/connectors/reconnect"):
        payload = json.loads(body.decode("utf-8")) if body else {}
        try:
            rec = store.connect(
                connector_id=str(payload.get("id") or ""),
                name=str(payload.get("name") or payload.get("id") or ""),
                url=str(payload.get("url") or ""),
                vendor=str(payload.get("vendor") or ""),
                token=str(payload.get("token") or ""),
                account_label=str(payload.get("account_label") or ""),
                env_key=str(payload.get("env_key") or ""),
                tagline=str(payload.get("tagline") or ""),
                description=str(payload.get("description") or ""),
                logo_url=str(payload.get("logo_url") or ""),
                try_prompts=payload.get("try_prompts"),
                read_only_tools=payload.get("read_only_tools"),
                write_delete_tools=payload.get("write_delete_tools"),
                transport=str(payload.get("transport") or ""),
                command=str(payload.get("command") or ""),
                args=payload.get("args"),
                extensions=server.runtime.extensions,
            )
            await server._send_json(writer, "200 OK", {"ok": True, "connector": rec})
        except Exception as exc:
            await server._send_json(writer, "400 Bad Request", {"error": str(exc)})
        return True

    if method == "POST" and path == "/connectors/oauth/start":
        payload = json.loads(body.decode("utf-8")) if body else {}
        try:
            res = await start_connector_oauth(
                connector_id=str(payload.get("id") or "gmail"),
                storage_dir=pathlib.Path(storage) if storage is not None else None,
                client_id=str(payload.get("client_id") or ""),
                client_secret=str(payload.get("client_secret") or ""),
                extensions=server.runtime.extensions,
            )
            await server._send_json(writer, "200 OK", res)
        except Exception as exc:
            await server._send_json(writer, "400 Bad Request", {"error": str(exc)})
        return True

    if method == "GET" and path == "/connectors/oauth/status":
        fid = (query.get("flow_id", [""])[0] or "").strip()
        await server._send_json(writer, "200 OK", get_connector_oauth_status(fid))
        return True

    if method == "POST" and path == "/connectors/disconnect":
        payload = json.loads(body.decode("utf-8")) if body else {}
        try:
            res = store.disconnect(
                str(payload.get("id") or ""),
                remove=bool(payload.get("remove", False)),
                extensions=server.runtime.extensions,
            )
            await server._send_json(writer, "200 OK", res)
        except Exception as exc:
            await server._send_json(writer, "400 Bad Request", {"error": str(exc)})
        return True

    if method == "POST" and path == "/plugins/create":
        payload = json.loads(body.decode("utf-8")) if body else {}
        try:
            from ...core.paths import default_storage_dir

            st_dir = pathlib.Path(storage) if storage is not None else default_storage_dir()
            rec = create_local_plugin(
                storage_dir=st_dir,
                name=str(payload.get("name") or ""),
                description=str(payload.get("description") or ""),
                instructions=str(payload.get("instructions") or ""),
                extensions=server.runtime.extensions,
            )
            await server._send_json(writer, "200 OK", {"ok": True, "plugin": rec})
        except Exception as exc:
            await server._send_json(writer, "400 Bad Request", {"error": str(exc)})
        return True

    return False
