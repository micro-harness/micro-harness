# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/streaming/routes/static.py - Zero-dependency static SPA file serving for the bundled Web UI.

"""Zero-dependency static SPA route handler for `SSEServer`.

Serves the built React Web UI (`index.html`, `/assets/*`, fonts, icons) from the
same HTTP port as the REST/SSE/WebSocket backend so end users need only a single
command (`micro-harness web`) with no Node.js runtime required.
"""

from __future__ import annotations

import asyncio
import mimetypes
import os
import pathlib
from typing import Any
from urllib.parse import unquote

_EXTRA_MIME: dict[str, str] = {
    ".html": "text/html; charset=utf-8",
    ".htm": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".mjs": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".ico": "image/x-icon",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
    ".ttf": "font/ttf",
    ".otf": "font/otf",
    ".map": "application/json; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
}

_ASSET_EXTS = frozenset(_EXTRA_MIME.keys()) | {".wasm", ".mp4", ".webm", ".mp3", ".wav"}
_API_PREFIXES = (
    "api/",
    "health",
    "settings",
    "events",
    "runs/",
    "sessions/",
    "providers/",
    "models",
    "files/",
    "browser/",
    "plugins/",
    "mcps/",
    "automations/",
    "commands/",
    "questions/",
    "oauth/",
    "update/",
)


def resolve_web_dist_dir(explicit: str | pathlib.Path | None = None) -> pathlib.Path | None:
    """Locate the built Web UI directory (packaged wheel or local git checkout)."""
    candidates: list[pathlib.Path] = []
    if explicit:
        candidates.append(pathlib.Path(explicit))
    env_dir = (
        os.environ.get("ZEROHARNESS_WEB_DIST", "").strip()
        or os.environ.get("MICRO_HARNESS_WEB_DIST", "").strip()
    )
    if env_dir:
        candidates.append(pathlib.Path(env_dir))

    here = pathlib.Path(__file__).resolve()
    # 1) Local repo checkout: <repo>/web-app/dist/ (freshest during dev)
    if len(here.parents) > 4:
        candidates.append(here.parents[4] / "web-app" / "dist")
    # 2) Current working directory checkout
    candidates.append(pathlib.Path.cwd() / "web-app" / "dist")
    # 3) Packaged inside wheel: src/harness/web_dist/
    candidates.append(here.parents[2] / "web_dist")

    for cand in candidates:
        try:
            resolved = cand.resolve()
            if resolved.is_dir() and (resolved / "index.html").is_file():
                return resolved
        except OSError:
            continue
    return None


def _guess_content_type(file_path: pathlib.Path) -> str:
    ext = file_path.suffix.lower()
    if ext in _EXTRA_MIME:
        return _EXTRA_MIME[ext]
    guessed, _ = mimetypes.guess_type(str(file_path))
    return guessed or "application/octet-stream"


async def handle_static_routes(
    server: Any,
    method: str,
    path: str,
    writer: asyncio.StreamWriter,
) -> bool:
    """Serve bundled Web UI static files & SPA fallback for GET/HEAD requests."""
    if method not in ("GET", "HEAD"):
        return False

    dist_dir: pathlib.Path | None = getattr(server, "web_dist", None)
    if dist_dir is None or not (dist_dir / "index.html").is_file():
        dist_dir = resolve_web_dist_dir()
        if dist_dir is None:
            return False
        server.web_dist = dist_dir

    rel = unquote(path).lstrip("/")
    if rel.startswith("web/"):
        rel = rel[len("web/"):]
    target: pathlib.Path | None = None
    is_spa_fallback = False

    if not rel or rel == "index.html":
        target = dist_dir / "index.html"
        is_spa_fallback = True
    else:
        try:
            candidate = (dist_dir / rel).resolve()
            if not candidate.is_relative_to(dist_dir):
                await server._send_json(writer, "403 Forbidden", {"error": "Path escapes web_dist"})
                return True
            if candidate.is_file():
                target = candidate
            elif (
                pathlib.Path(rel).suffix.lower() not in _ASSET_EXTS
                and not any(rel == p.rstrip("/") or rel.startswith(p) for p in _API_PREFIXES)
            ):
                # Client-side SPA route fallback
                target = dist_dir / "index.html"
                is_spa_fallback = True
        except OSError:
            return False

    if target is None or not target.is_file():
        return False

    try:
        data = await asyncio.to_thread(target.read_bytes)
    except OSError:
        return False

    content_type = _guess_content_type(target)
    if not is_spa_fallback and rel.startswith("assets/"):
        cache_ctrl = "public, max-age=31536000, immutable"
    else:
        cache_ctrl = "no-cache"

    header_bytes = (
        "HTTP/1.1 200 OK\r\n"
        f"Content-Type: {content_type}\r\n"
        f"Content-Length: {len(data)}\r\n"
        f"Cache-Control: {cache_ctrl}\r\n"
        "X-Content-Type-Options: nosniff\r\n"
        "Connection: close\r\n\r\n"
    ).encode("ascii")

    writer.write(header_bytes if method == "HEAD" else (header_bytes + data))
    await writer.drain()
    return True
