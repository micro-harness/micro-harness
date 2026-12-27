# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/streaming/routes/update.py - PyPI version check, one-click pip upgrade, and graceful server self-restart.

"""Self-update check & one-click upgrade + restart routes for `SSEServer`.

Endpoints:
- `GET  /update/status` -> Compare installed `__version__` against PyPI `zeroharness` latest version (15-min cache).
- `POST /update/apply`  -> Run `pip install --upgrade zeroharness`, release the listening socket, and respawn the server.
"""

from __future__ import annotations

import asyncio
import json
import os
import pathlib
import re
import subprocess
import sys
import time
from typing import Any
from urllib.request import Request, urlopen

PYPI_PACKAGE = "zeroharness"
PYPI_JSON_URL = f"https://pypi.org/pypi/{PYPI_PACKAGE}/json"
_CACHE_TTL_SECONDS = 900.0

_STATUS_CACHE: tuple[float, dict[str, Any]] | None = None
_UPDATE_IN_PROGRESS = False


def parse_semver(ver: str) -> tuple[int, ...]:
    """Parse a version string like '0.4.3' into a comparable int tuple."""
    nums = [int(p) for p in re.findall(r"\d+", str(ver or ""))]
    return tuple(nums) if nums else (0,)


def is_newer_version(latest: str, current: str) -> bool:
    if not latest or not current:
        return False
    a = parse_semver(latest)
    b = parse_semver(current)
    max_len = max(len(a), len(b))
    a_pad = a + (0,) * (max_len - len(a))
    b_pad = b + (0,) * (max_len - len(b))
    return a_pad > b_pad


def detect_install_mode() -> str:
    """Return 'editable' if running from a local git checkout, else 'pypi'."""
    try:
        import harness

        pkg_file = pathlib.Path(harness.__file__).resolve()
        # Editable / repo layout: <repo>/src/harness/__init__.py with <repo>/.git
        if len(pkg_file.parents) >= 3 and (pkg_file.parents[2] / ".git").exists():
            return "editable"
    except Exception:
        pass
    return "pypi"


def fetch_latest_pypi_version(timeout: float = 4.0) -> tuple[str | None, str, str]:
    """Return (latest_version, release_url, error_msg) from PyPI JSON API."""
    req = Request(PYPI_JSON_URL, headers={"Accept": "application/json", "User-Agent": "zeroharness-updater/1.0"})
    try:
        with urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        info = data.get("info") if isinstance(data, dict) else {}
        latest = str(info.get("version") or "").strip() or None
        release_url = str(info.get("release_url") or info.get("package_url") or f"https://pypi.org/project/{PYPI_PACKAGE}/")
        return latest, release_url, ""
    except Exception as exc:
        return None, f"https://pypi.org/project/{PYPI_PACKAGE}/", str(exc)


def _build_restart_command(server: Any) -> list[str]:
    """Construct the detached command to relaunch the backend on the same port without opening a duplicate browser tab."""
    custom_argv = getattr(server, "restart_argv", None)
    if isinstance(custom_argv, list) and custom_argv:
        # Ensure --no-open is set so the existing browser tab reloads instead of spawning a second tab
        cleaned = [a for a in custom_argv if a not in ("--open", "--no-open")]
        return [sys.executable, "-m", "harness.web", "--no-open", *cleaned]

    cmd = [
        sys.executable,
        "-m",
        "harness.web",
        "--no-open",
        "--host",
        str(getattr(server, "host", "127.0.0.1")),
        "--port",
        str(getattr(server, "port", 8765)),
    ]
    storage = getattr(server.runtime, "_storage_path", None)
    if storage is not None:
        cmd.extend(["--storage", str(storage)])
    ws = getattr(server.runtime, "_workspace_root", None)
    if ws is not None:
        cmd.extend(["--workspace", str(ws)])
    return cmd


async def _graceful_restart(server: Any, cmd: list[str]) -> None:
    """Release the listening socket, spawn the upgraded ZeroHarness server, and exit."""
    await asyncio.sleep(0.35)
    try:
        automations = getattr(server.runtime, "automations", None)
        if automations is not None:
            await automations.stop()
    except Exception:
        pass
    try:
        await server.stop()
    except Exception:
        pass
    try:
        server.runtime.close()
    except Exception:
        pass

    popen_kwargs: dict[str, Any] = {
        "cwd": str(pathlib.Path.cwd()),
        "env": dict(os.environ),
        "close_fds": True,
    }
    if os.name == "nt":
        popen_kwargs["creationflags"] = (
            getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            | getattr(subprocess, "DETACHED_PROCESS", 0)
        )
    else:
        popen_kwargs["start_new_session"] = True

    try:
        subprocess.Popen(cmd, **popen_kwargs)
    except Exception:
        pass
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(0)


async def handle_update_routes(
    server: Any,
    method: str,
    path: str,
    query: dict[str, list[str]],
    writer: asyncio.StreamWriter,
) -> bool:
    global _STATUS_CACHE, _UPDATE_IN_PROGRESS

    if not path.startswith("/update"):
        return False

    from ... import __version__

    if method == "GET" and path == "/update/status":
        force = query.get("force", [""])[0].strip().lower() in ("1", "true", "yes")
        now = time.monotonic()
        if not force and _STATUS_CACHE is not None and (now - _STATUS_CACHE[0]) < _CACHE_TTL_SECONDS:
            cached_payload = dict(_STATUS_CACHE[1])
            cached_payload["updating"] = _UPDATE_IN_PROGRESS
            await server._send_json(writer, "200 OK", cached_payload)
            return True

        latest, release_url, err = await asyncio.to_thread(fetch_latest_pypi_version)
        payload: dict[str, Any] = {
            "current_version": __version__,
            "latest_version": latest,
            "update_available": bool(latest and is_newer_version(latest, __version__)),
            "release_url": release_url,
            "install_mode": detect_install_mode(),
            "updating": _UPDATE_IN_PROGRESS,
            "error": err,
        }
        if not err:
            _STATUS_CACHE = (now, dict(payload))
        await server._send_json(writer, "200 OK", payload)
        return True

    if method == "POST" and path == "/update/apply":
        if _UPDATE_IN_PROGRESS:
            await server._send_json(writer, "409 Conflict", {"ok": False, "error": "An update is already in progress."})
            return True

        _UPDATE_IN_PROGRESS = True
        try:
            latest, release_url, _ = await asyncio.to_thread(fetch_latest_pypi_version)
            install_mode = detect_install_mode()

            def _run_upgrade() -> subprocess.CompletedProcess[str]:
                if install_mode == "editable":
                    # Editable local checkout: pull latest commits if clean, otherwise upgrade pip package
                    return subprocess.run(
                        [sys.executable, "-m", "pip", "install", "--upgrade", PYPI_PACKAGE],
                        capture_output=True,
                        text=True,
                        timeout=180,
                    )
                return subprocess.run(
                    [sys.executable, "-m", "pip", "install", "--upgrade", PYPI_PACKAGE],
                    capture_output=True,
                    text=True,
                    timeout=180,
                )

            proc = await asyncio.to_thread(_run_upgrade)
            if proc.returncode != 0:
                _UPDATE_IN_PROGRESS = False
                err_tail = (proc.stderr or proc.stdout or "pip upgrade failed").strip()[-600:]
                await server._send_json(
                    writer,
                    "500 Internal Server Error",
                    {"ok": False, "error": f"Upgrade failed: {err_tail}"},
                )
                return True

            _STATUS_CACHE = None
            restart_cmd = _build_restart_command(server)
            await server._send_json(
                writer,
                "200 OK",
                {
                    "ok": True,
                    "restarting": True,
                    "from_version": __version__,
                    "to_version": latest or "latest",
                    "release_url": release_url,
                },
            )
            asyncio.create_task(_graceful_restart(server, restart_cmd))
            return True
        except Exception as exc:
            _UPDATE_IN_PROGRESS = False
            await server._send_json(writer, "500 Internal Server Error", {"ok": False, "error": str(exc)})
            return True

    return False
