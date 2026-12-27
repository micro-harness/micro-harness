# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/web.py - One-command launcher that starts the ZeroHarness backend + Web UI and opens the browser.

"""One-command launcher for the ZeroHarness Web UI.

Usage:
    zeroharness web                 # Serve bundled Web UI + API on one port and open browser
    zeroharness-web                 # Equivalent standalone script entrypoint
    zeroharness web --no-open       # Start without auto-opening a browser tab
    zeroharness web --dev           # Start backend + Vite HMR dev server together (in a git clone)
"""

from __future__ import annotations

import asyncio
import os
import pathlib
import shutil
import subprocess
import sys

from .server import _load_local_env, _pick_available_port, _serve, build_server_arg_parser, open_browser_soon
from .streaming.routes.static import resolve_web_dist_dir


def _find_web_app_source_dir() -> pathlib.Path | None:
    here = pathlib.Path(__file__).resolve()
    candidates = [
        pathlib.Path.cwd() / "web-app",
    ]
    if len(here.parents) > 2:
        candidates.append(here.parents[2] / "web-app")
    for cand in candidates:
        if (cand / "package.json").is_file():
            return cand.resolve()
    return None


def _ensure_web_dist(explicit: str | None) -> pathlib.Path | None:
    found = resolve_web_dist_dir(explicit)
    if found is not None:
        return found

    web_src = _find_web_app_source_dir()
    npm = shutil.which("npm")
    if web_src is None or npm is None:
        return None

    print(f"Web UI bundle not built yet — building once in {web_src}...", flush=True)
    if not (web_src / "node_modules").is_dir():
        res_install = subprocess.run([npm, "install"], cwd=str(web_src))
        if res_install.returncode != 0:
            return None
    res_build = subprocess.run([npm, "run", "build"], cwd=str(web_src))
    if res_build.returncode != 0:
        return None
    return resolve_web_dist_dir(explicit)


async def _run_dev_mode(args: object) -> int:
    """Start Python SSEServer + Vite dev server side-by-side in one terminal."""
    web_src = _find_web_app_source_dir()
    npm = shutil.which("npm")
    if web_src is None or npm is None:
        print("Error: --dev requires a local checkout with web-app/ and npm installed.", file=sys.stderr)
        return 1

    vite_port = _pick_available_port("127.0.0.1", 5173)
    vite_url = f"http://localhost:{vite_port}"
    print(f"Starting Vite dev server at {vite_url}...", flush=True)
    vite_proc = subprocess.Popen(
        [npm, "run", "dev", "--", "--port", str(vite_port), "--strictPort"],
        cwd=str(web_src),
        env={**os.environ},
    )
    if getattr(args, "open", True):
        open_browser_soon(vite_url, delay_seconds=1.2)
    setattr(args, "open", False)
    try:
        return await _serve(args)  # type: ignore[arg-type]
    finally:
        if vite_proc.poll() is None:
            vite_proc.terminate()
            try:
                vite_proc.wait(timeout=4)
            except subprocess.TimeoutExpired:
                vite_proc.kill()


def main(argv: list[str] | None = None) -> int:
    _load_local_env()
    parser = build_server_arg_parser(
        prog="zeroharness web",
        description="Start ZeroHarness backend + Web UI on one port and open it in your browser",
        default_open=True,
    )
    parser.add_argument(
        "--dev",
        action="store_true",
        help="Run Vite HMR dev server alongside the Python backend (requires local web-app/ checkout & npm)",
    )
    args = parser.parse_args(argv)

    if args.dev:
        return asyncio.run(_run_dev_mode(args))

    dist_dir = _ensure_web_dist(args.web_dist)
    if dist_dir is None:
        print(
            "Warning: Bundled Web UI assets were not found.\n"
            "  If running from a git clone, build once with:\n"
            "    cd web-app && npm install && npm run build\n"
            "  Starting API server anyway...",
            file=sys.stderr,
            flush=True,
        )
    else:
        args.web_dist = str(dist_dir)

    return asyncio.run(_serve(args))


if __name__ == "__main__":
    raise SystemExit(main())
