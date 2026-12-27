# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/server.py - CLI launcher for the ZeroHarness SSE/REST/Web UI backend server.

"""CLI launcher for the ZeroHarness SSE/REST/Web UI backend server.

Usage:
    zeroharness-server --port 8765 --coding-tools
    zeroharness-server --open              # start server + open Web UI in browser
    zeroharness web                        # one-command Web UI launcher
"""

from __future__ import annotations

import argparse
import asyncio
import errno
import os
import pathlib
import socket
import threading
import time
import webbrowser

from .core.agent import Agent
from .core.credentials import _read_dotenv
from .core.prompts import DEFAULT_SYSTEM_PROMPT
from .core.runtime import Runtime
from .core.types import Budget
from .streaming.routes.static import resolve_web_dist_dir
from .streaming.server import SSEServer


def _default_storage_dir() -> str:
    return str(pathlib.Path.home() / ".zeroharness")


def _load_local_env() -> None:
    candidates = (
        pathlib.Path.cwd() / ".env",
        pathlib.Path.home() / ".zeroharness" / ".env",
        pathlib.Path.home() / ".micro-harness" / ".env",
        pathlib.Path(__file__).resolve().parents[2] / ".env",
    )
    for candidate in candidates:
        for k, v in _read_dotenv(candidate).items():
            os.environ.setdefault(k, v)


def _auto_select_default_model(storage_path: pathlib.Path) -> str:
    """Pick a ready-to-use model from any configured OAuth/cloud provider, falling back gracefully."""
    from .providers.catalog import get_provider
    from .providers.oauth import OAuthProviderManager

    try:
        oauth_mgr = OAuthProviderManager(storage_path)
        for p in oauth_mgr.list_providers():
            if p.get("connected") and p.get("models"):
                return f"{p['id']}:{p['models'][0]}"
    except Exception:
        pass

    preferred = (
        ("nvidia", "nvidia/nemotron-3.5-super-vl-120b-a12b"),
        ("openai", "gpt-5.2"),
        ("anthropic", "claude-sonnet-4-6"),
        ("google", "gemini-2.5-pro"),
        ("openrouter", "anthropic/claude-sonnet-4.5"),
        ("groq", "llama-3.3-70b-versatile"),
        ("deepseek", "deepseek-chat"),
    )
    for pid, default_mid in preferred:
        prof = get_provider(pid)
        if prof is not None and prof.resolve_api_key():
            mid = default_mid if default_mid in prof.models else (next(iter(prof.models), default_mid))
            return f"{pid}:{mid}"
    return "nvidia:nvidia/nemotron-3.5-super-vl-120b-a12b"


def _pick_available_port(
    host: str,
    preferred_port: int,
    *,
    strict: bool = False,
    wait_seconds: float = 0.0,
    max_scan: int = 20,
) -> int:
    """Return `preferred_port` if free (optionally waiting up to `wait_seconds` during restart), else scan upward."""
    if preferred_port == 0:
        return 0
    if wait_seconds > 0:
        deadline = time.monotonic() + wait_seconds
        while time.monotonic() < deadline:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                try:
                    s.bind((host, preferred_port))
                    return preferred_port
                except OSError as exc:
                    if exc.errno in (errno.EADDRINUSE, 10048, 10013):
                        time.sleep(0.15)
                        continue
                    break
    if strict:
        return preferred_port
    for offset in range(max_scan + 1):
        candidate = preferred_port + offset
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind((host, candidate))
                return candidate
            except OSError as exc:
                if exc.errno in (errno.EADDRINUSE, 10048, 10013):
                    continue
                return preferred_port
    return preferred_port


def open_browser_soon(url: str, delay_seconds: float = 0.25) -> None:
    """Open `url` in the user's default browser on a daemon thread after a brief startup delay."""

    def _runner() -> None:
        if delay_seconds > 0:
            time.sleep(delay_seconds)
        try:
            webbrowser.open(url, new=2)
        except Exception:
            pass

    threading.Thread(target=_runner, name="mh-open-browser", daemon=True).start()


def build_server_arg_parser(
    *,
    prog: str = "zeroharness-server",
    description: str = "SSE/REST backend & Web UI server for ZeroHarness",
    default_open: bool = False,
) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog=prog, description=description)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--strict-port", action="store_true", help="Fail instead of picking the next free port if --port is in use")
    parser.add_argument("--model", default=None)
    parser.add_argument("--storage", default=_default_storage_dir())
    parser.add_argument("--workspace", default=None)
    parser.add_argument("--permission", default="workspace-write")
    parser.add_argument("--coding-tools", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--mirage", action="store_true")
    parser.add_argument("--web-dist", default=None, help="Path to built Web UI dist/ directory")
    parser.add_argument("--restarting", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument(
        "--open",
        action=argparse.BooleanOptionalAction,
        default=default_open,
        help="Automatically open the Web UI in your default browser",
    )
    return parser


async def _serve(args: argparse.Namespace) -> int:
    import json

    storage_dir = pathlib.Path(args.storage)
    # Load storage-scoped .env (e.g. ~/.zeroharness/.env) so UI-saved keys always survive restarts & upgrades
    for k, v in _read_dotenv(storage_dir / ".env").items():
        os.environ.setdefault(k, v)

    saved: dict[str, object] = {}
    settings_path = storage_dir / "ui_settings.json"
    if settings_path.is_file():
        try:
            saved = json.loads(settings_path.read_text(encoding="utf-8"))
        except Exception:
            saved = {}

    chosen_model = args.model or str(saved.get("model") or "") or _auto_select_default_model(pathlib.Path(args.storage))
    chosen_workspace = args.workspace or (
        str(saved["workspace_root"])
        if saved.get("workspace_root") and pathlib.Path(str(saved["workspace_root"])).is_dir()
        else None
    )
    genui_enabled = bool(saved.get("genui_enabled", False))
    mirage_enabled = bool(args.mirage or saved.get("mirage_enabled", False))
    time_context = bool(saved.get("time_context", False))
    recaps_enabled = bool(saved.get("recaps_enabled", True))

    rt = Runtime(
        storage=args.storage,
        workspace_root=chosen_workspace,
        permission_mode=args.permission,
        time_context=time_context,
        agent_instructions=True,
        enable_todo=True,
        enable_coding_tools=args.coding_tools,
        enable_web_tools=True,
        enable_goal_tools=True,
        enable_delegation=args.coding_tools,
        enable_extensions=True,
        enable_hot_reload=True,
        enable_automations=True,
        enable_genui=genui_enabled,
        repeat_guard=True,
        mirage_enabled=mirage_enabled,
    )
    agent = Agent(
        id="server",
        model=chosen_model,
        instructions=DEFAULT_SYSTEM_PROMPT,
        budget=Budget(max_steps=500, max_tokens=None),
    )
    chosen_port = _pick_available_port(
        args.host,
        int(args.port),
        strict=bool(getattr(args, "strict_port", False)),
        wait_seconds=8.0 if getattr(args, "restarting", False) else 0.0,
    )
    if chosen_port != int(args.port) and int(args.port) != 0:
        print(f"Port {args.port} is busy — switching to http://{args.host}:{chosen_port}", flush=True)

    restart_argv = [
        "--host",
        str(args.host),
        "--port",
        str(chosen_port),
        "--storage",
        str(args.storage),
        "--permission",
        str(args.permission),
        "--coding-tools" if args.coding_tools else "--no-coding-tools",
    ]
    if args.model:
        restart_argv.extend(["--model", str(args.model)])
    if args.workspace:
        restart_argv.extend(["--workspace", str(args.workspace)])
    if args.mirage:
        restart_argv.append("--mirage")
    if getattr(args, "web_dist", None):
        restart_argv.extend(["--web-dist", str(args.web_dist)])

    web_dist = resolve_web_dist_dir(getattr(args, "web_dist", None))
    srv = SSEServer(
        rt,
        host=args.host,
        port=chosen_port,
        default_agent=agent,
        web_dist=web_dist,
        restart_argv=restart_argv,
        recaps_enabled=recaps_enabled,
    )
    host, port = await srv.start()
    await rt.automations.start(rt, agent=agent)

    browse_host = "127.0.0.1" if host in ("0.0.0.0", "::", "") else host
    url = f"http://{browse_host}:{port}"
    ui_note = f" | Web UI ready at {url}" if srv.web_dist is not None else ""
    print(f"ZeroHarness server listening on {url} (model={chosen_model}){ui_note}", flush=True)
    if getattr(args, "open", False):
        if srv.web_dist is None:
            print("Note: Web UI bundle not found; opening API server URL anyway.", flush=True)
        open_browser_soon(url)

    try:
        await asyncio.Event().wait()
    except (KeyboardInterrupt, asyncio.CancelledError):
        pass
    finally:
        await rt.automations.stop()
        await srv.stop()
        rt.close()
    return 0


def main(argv: list[str] | None = None) -> int:
    _load_local_env()
    parser = build_server_arg_parser()
    args = parser.parse_args(argv)
    return asyncio.run(_serve(args))


if __name__ == "__main__":
    raise SystemExit(main())
