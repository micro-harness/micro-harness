# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/streaming/routes/files.py - Workspace file tree, read, write, and create endpoints.

from __future__ import annotations

import asyncio
import base64
import json
import mimetypes
import pathlib
from typing import Any


async def handle_file_routes(
    server: Any,
    method: str,
    path: str,
    query: dict[str, list[str]],
    headers: dict[str, str],
    body: bytes,
    reader: asyncio.StreamReader,
    writer: asyncio.StreamWriter,
) -> bool:
    if not path.startswith("/files/"):
        return False

    if method == "GET" and path == "/files/tree":
        root = pathlib.Path(server.runtime._workspace_root).resolve()
        rel = query.get("path", [""])[0].replace("\\", "/").strip("/")
        q = query.get("q", [""])[0].strip().lower()
        try:
            target = (root / rel).resolve() if rel else root
            if target != root and not target.is_relative_to(root):
                await server._send_json(writer, "403 Forbidden", {"error": "Path escapes workspace root"})
                return True
        except Exception as exc:
            await server._send_json(writer, "400 Bad Request", {"error": str(exc)})
            return True

        from ...core.paths import IGNORED_DATA_DIRS

        skip_search_dirs = {
            ".git",
            "node_modules",
            "__pycache__",
            ".venv",
            "venv",
            ".mypy_cache",
            ".pytest_cache",
            ".ruff_cache",
            "dist",
            "build",
            ".next",
            *IGNORED_DATA_DIRS,
        }
        entries: list[dict[str, Any]] = []
        truncated = False

        def _make_entry(p: pathlib.Path, is_dir: bool) -> dict[str, Any]:
            try:
                st = p.stat()
                size = 0 if is_dir else int(st.st_size)
                mtime = float(st.st_mtime)
            except OSError:
                size = 0
                mtime = 0.0
            rel_p = p.relative_to(root).as_posix()
            return {
                "name": p.name,
                "path": rel_p,
                "is_dir": is_dir,
                "size": size,
                "ext": "" if is_dir else p.suffix.lower(),
                "mtime": mtime,
                "hidden": p.name.startswith("."),
                "mime_type": "" if is_dir else (mimetypes.guess_type(p.name)[0] or ""),
            }

        if q:
            max_hits = 150
            stack = [target if target.is_dir() else root]
            visited = 0
            while stack and len(entries) < max_hits and visited < 12000:
                cur = stack.pop()
                try:
                    children = sorted(cur.iterdir(), key=lambda x: x.name.lower())
                except OSError:
                    continue
                for child in children:
                    visited += 1
                    if visited >= 12000:
                        truncated = True
                        break
                    try:
                        is_d = child.is_dir()
                    except OSError:
                        continue
                    if is_d and child.name in skip_search_dirs:
                        continue
                    rel_p = child.relative_to(root).as_posix()
                    if q in child.name.lower() or q in rel_p.lower():
                        entries.append(_make_entry(child, is_d))
                        if len(entries) >= max_hits:
                            truncated = True
                            break
                    if is_d:
                        stack.append(child)
            entries.sort(
                key=lambda e: (
                    0 if e["name"].lower().startswith(q) else 1,
                    0 if e["is_dir"] else 1,
                    e["path"].lower(),
                )
            )
        else:
            if not target.is_dir():
                await server._send_json(writer, "400 Bad Request", {"error": "Not a directory"})
                return True
            try:
                raw_children = list(target.iterdir())
            except OSError as exc:
                await server._send_json(writer, "400 Bad Request", {"error": str(exc)})
                return True
            for child in raw_children:
                try:
                    is_d = child.is_dir()
                except OSError:
                    continue
                entries.append(_make_entry(child, is_d))
            entries.sort(key=lambda e: (0 if e["is_dir"] else 1, e["name"].lower()))
            if len(entries) > 500:
                entries = entries[:500]
                truncated = True

        await server._send_json(
            writer,
            "200 OK",
            {
                "workspace_root": str(root),
                "workspace_name": root.name or str(root),
                "path": rel,
                "query": q,
                "entries": entries,
                "truncated": truncated,
            },
        )
        return True

    if method == "GET" and path == "/files/read":
        root = pathlib.Path(server.runtime._workspace_root).resolve()
        raw_req = query.get("path", [""])[0].strip()
        if not raw_req:
            await server._send_json(writer, "400 Bad Request", {"error": "path is required"})
            return True
        try:
            cand = pathlib.Path(raw_req)
            if cand.is_absolute():
                target = cand.resolve()
            else:
                rel = raw_req.replace("\\", "/").strip("/")
                target = (root / rel).resolve()
                if target != root and not target.is_relative_to(root):
                    await server._send_json(writer, "403 Forbidden", {"error": "Path escapes workspace root"})
                    return True
        except Exception as exc:
            await server._send_json(writer, "400 Bad Request", {"error": str(exc)})
            return True
        if not target.is_file():
            await server._send_json(writer, "404 Not Found", {"error": f"File not found: {raw_req}"})
            return True
        display_path = target.relative_to(root).as_posix() if target.is_relative_to(root) else target.as_posix()

        st = target.stat()
        size = int(st.st_size)
        ext = target.suffix.lower()
        mime_type = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        image_exts = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".bmp", ".svg"}
        is_image = ext in image_exts

        if is_image and ext != ".svg":
            max_img = 6 * 1024 * 1024
            if size > max_img:
                await server._send_json(
                    writer,
                    "200 OK",
                    {
                        "path": display_path,
                        "abs_path": str(target),
                        "name": target.name,
                        "ext": ext,
                        "size": size,
                        "mtime": float(st.st_mtime),
                        "mime_type": mime_type,
                        "is_binary": True,
                        "is_image": True,
                        "truncated": True,
                        "content": "",
                        "data_base64": "",
                        "line_count": 0,
                    },
                )
                return True
            raw_bytes = target.read_bytes()
            await server._send_json(
                writer,
                "200 OK",
                {
                    "path": display_path,
                    "abs_path": str(target),
                    "name": target.name,
                    "ext": ext,
                    "size": size,
                    "mtime": float(st.st_mtime),
                    "mime_type": mime_type,
                    "is_binary": True,
                    "is_image": True,
                    "truncated": False,
                    "content": "",
                    "data_base64": base64.b64encode(raw_bytes).decode("ascii"),
                    "line_count": 0,
                },
            )
            return True

        max_text = 512 * 1024
        with target.open("rb") as fh:
            sample = fh.read(max_text + 1)
        truncated = len(sample) > max_text
        if truncated:
            sample = sample[:max_text]

        if b"\x00" in sample[:8192]:
            await server._send_json(
                writer,
                "200 OK",
                {
                    "path": display_path,
                    "abs_path": str(target),
                    "name": target.name,
                    "ext": ext,
                    "size": size,
                    "mtime": float(st.st_mtime),
                    "mime_type": mime_type,
                    "is_binary": True,
                    "is_image": False,
                    "truncated": False,
                    "content": "",
                    "data_base64": "",
                    "line_count": 0,
                },
            )
            return True

        try:
            text_content = sample.decode("utf-8")
        except UnicodeDecodeError:
            text_content = sample.decode("utf-8", errors="replace")

        data_b64 = ""
        if ext == ".svg" and not truncated:
            data_b64 = base64.b64encode(sample).decode("ascii")
            mime_type = "image/svg+xml"

        await server._send_json(
            writer,
            "200 OK",
            {
                "path": display_path,
                "abs_path": str(target),
                "name": target.name,
                "ext": ext,
                "size": size,
                "mtime": float(st.st_mtime),
                "mime_type": mime_type,
                "is_binary": False,
                "is_image": ext == ".svg",
                "truncated": truncated,
                "content": text_content,
                "data_base64": data_b64,
                "line_count": text_content.count("\n") + (1 if text_content else 0),
            },
        )
        return True

    if method == "POST" and path == "/files/write":
        root = pathlib.Path(server.runtime._workspace_root).resolve()
        payload = json.loads(body.decode("utf-8")) if body else {}
        rel = str(payload.get("path") or "").replace("\\", "/").strip("/")
        content = payload.get("content")
        if not rel or not isinstance(content, str):
            await server._send_json(writer, "400 Bad Request", {"error": "path and string content are required"})
            return True
        try:
            target = (root / rel).resolve()
            if target == root or not target.is_relative_to(root):
                await server._send_json(writer, "403 Forbidden", {"error": "Path escapes workspace root"})
                return True
        except Exception as exc:
            await server._send_json(writer, "400 Bad Request", {"error": str(exc)})
            return True
        if target.exists() and target.is_dir():
            await server._send_json(writer, "400 Bad Request", {"error": "Cannot write to a directory"})
            return True
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("w", encoding="utf-8", newline="") as fh:
            fh.write(content)
        st = target.stat()
        await server._send_json(
            writer,
            "200 OK",
            {
                "ok": True,
                "path": target.relative_to(root).as_posix(),
                "size": int(st.st_size),
                "mtime": float(st.st_mtime),
                "line_count": content.count("\n") + (1 if content else 0),
            },
        )
        return True

    if method == "POST" and path == "/files/create":
        root = pathlib.Path(server.runtime._workspace_root).resolve()
        payload = json.loads(body.decode("utf-8")) if body else {}
        rel = str(payload.get("path") or "").replace("\\", "/").strip("/")
        is_dir = bool(payload.get("is_dir", False))
        content = str(payload.get("content") or "")
        if not rel:
            await server._send_json(writer, "400 Bad Request", {"error": "path is required"})
            return True
        try:
            target = (root / rel).resolve()
            if target == root or not target.is_relative_to(root):
                await server._send_json(writer, "403 Forbidden", {"error": "Path escapes workspace root"})
                return True
        except Exception as exc:
            await server._send_json(writer, "400 Bad Request", {"error": str(exc)})
            return True
        if target.exists():
            await server._send_json(writer, "409 Conflict", {"error": f"Already exists: {rel}"})
            return True
        if is_dir:
            target.mkdir(parents=True, exist_ok=True)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("w", encoding="utf-8", newline="") as fh:
                fh.write(content)
        await server._send_json(
            writer,
            "200 OK",
            {
                "ok": True,
                "path": target.relative_to(root).as_posix(),
                "is_dir": is_dir,
            },
        )
        return True

    return False
