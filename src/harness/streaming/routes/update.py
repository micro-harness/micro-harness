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
PYPI_SIMPLE_URL = f"https://pypi.org/simple/{PYPI_PACKAGE}/"
PYPI_JSON_URL = f"https://pypi.org/pypi/{PYPI_PACKAGE}/json"
_CACHE_TTL_SECONDS = 60.0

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
    """Return (latest_version, release_url, error_msg) using PyPI PEP 691 Simple API (instant purge) with JSON fallback."""
    # 1) PEP 691 Simple JSON API (purged immediately on upload — same endpoint pip uses)
    try:
        req = Request(
            PYPI_SIMPLE_URL,
            headers={
                "Accept": "application/vnd.pypi.simple.v1+json",
                "Cache-Control": "no-cache",
                "User-Agent": "zeroharness-updater/1.0",
            },
        )
        with urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        versions: list[str] = []
        for entry in data.get("files") or []:
            if not isinstance(entry, dict) or entry.get("yanked"):
                continue
            fname = str(entry.get("filename") or "")
            m = re.match(rf"^{re.escape(PYPI_PACKAGE)}-([0-9]+(?:\.[0-9]+)*)(?:-|\.tar\.gz)", fname, re.IGNORECASE)
            if m:
                versions.append(m.group(1))
        if versions:
            latest = max(versions, key=parse_semver)
            return latest, f"https://pypi.org/project/{PYPI_PACKAGE}/{latest}/", ""
    except Exception:
        pass

    # 2) Fallback to legacy PyPI JSON API
    req = Request(
        PYPI_JSON_URL,
        headers={
            "Accept": "application/json",
            "Cache-Control": "no-cache",
            "User-Agent": "zeroharness-updater/1.0",
        },
    )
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
        # Ensure --no-open and --restarting are set so it waits for the same port & doesn't open a second tab
        cleaned = [a for a in custom_argv if a not in ("--open", "--no-open", "--restarting")]
        return [sys.executable, "-m", "harness.web", "--no-open", "--restarting", *cleaned]

    cmd = [
        sys.executable,
        "-m",
        "harness.web",
        "--no-open",
        "--restarting",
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
    """Release the listening socket without blocking on open SSE streams, spawn the upgraded server, and exit."""
    await asyncio.sleep(0.25)
    try:
        automations = getattr(server.runtime, "automations", None)
        if automations is not None:
            await asyncio.wait_for(automations.stop(), timeout=0.5)
    except Exception:
        pass

    # Immediately close the listening socket (do NOT block forever on open /events SSE connections!)
    try:
        raw_srv = getattr(server, "_server", None)
        if raw_srv is not None:
            raw_srv.close()
            server._server = None
    except Exception:
        pass
    try:
        server.runtime.close()
    except Exception:
        pass

    # Redirect stdio cleanly so DETACHED_PROCESS on Windows never crashes with invalid console handles
    log_fp = None
    try:
        storage = getattr(server.runtime, "_storage_path", None) or (pathlib.Path.home() / ".zeroharness")
        log_dir = pathlib.Path(storage)
        log_dir.mkdir(parents=True, exist_ok=True)
        log_fp = open(log_dir / "restart.log", "a", encoding="utf-8")
        log_fp.write(f"\n--- ZeroHarness auto-restart ({time.strftime('%Y-%m-%d %H:%M:%S')}) ---\ncmd: {cmd}\n")
        log_fp.flush()
    except Exception:
        log_fp = None

    popen_kwargs: dict[str, Any] = {
        "cwd": str(pathlib.Path.cwd()),
        "env": dict(os.environ),
        "stdin": subprocess.DEVNULL,
        "stdout": log_fp if log_fp is not None else subprocess.DEVNULL,
        "stderr": log_fp if log_fp is not None else subprocess.DEVNULL,
    }
    if os.name == "nt":
        si = subprocess.STARTUPINFO()
        si.dwFlags |= getattr(subprocess, "STARTF_USESHOWWINDOW", 0)
        si.wShowWindow = getattr(subprocess, "SW_HIDE", 0)
        popen_kwargs["startupinfo"] = si
        # Note: never combine DETACHED_PROCESS with CREATE_NO_WINDOW on Windows;
        # CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP runs silently without popping a terminal window.
        popen_kwargs["creationflags"] = (
            getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            | getattr(subprocess, "CREATE_NO_WINDOW", 0)
        )
    else:
        popen_kwargs["start_new_session"] = True
        popen_kwargs["close_fds"] = True

    try:
        subprocess.Popen(cmd, **popen_kwargs)
    except Exception as exc:
        if log_fp is not None:
            try:
                log_fp.write(f"Failed to spawn replacement process: {exc}\n")
                log_fp.flush()
            except Exception:
                pass
    finally:
        if log_fp is not None:
            try:
                log_fp.close()
            except Exception:
                pass

    await asyncio.sleep(0.1)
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
        if not err and (not latest or not is_newer_version(__version__, latest)):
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
                run_kwargs: dict[str, Any] = {
                    "capture_output": True,
                    "text": True,
                    "timeout": 180,
                }
                if os.name == "nt":
                    run_kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
                return subprocess.run(
                    [sys.executable, "-m", "pip", "install", "--upgrade", PYPI_PACKAGE],
                    **run_kwargs,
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
