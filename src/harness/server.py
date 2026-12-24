# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/server.py - CLI launcher for the `micro-harness` SSE/REST backend server.

"""CLI launcher for the `micro-harness` SSE/REST backend server.

Usage:
    $env:PYTHONPATH="src"
    python -m harness.server --model nvidia:qwen/qwen4-35b-a3b --port 8765 --coding-tools
"""

from __future__ import annotations

import argparse
import asyncio
import os
import pathlib

from .core.agent import Agent
from .core.compaction import ContextCompactor
from .core.credentials import _read_dotenv
from .core.prompts import DEFAULT_SYSTEM_PROMPT
from .core.runtime import Runtime
from .core.soul import compose_system_prompt, load_soul
from .core.types import Budget
from .streaming.server import SSEServer


def _load_local_env() -> None:
    for candidate in (pathlib.Path.cwd() / ".env", pathlib.Path(__file__).resolve().parents[2] / ".env"):
        for k, v in _read_dotenv(candidate).items():
            os.environ.setdefault(k, v)


async def _serve(args: argparse.Namespace) -> int:
    import json

    saved: dict[str, object] = {}
    settings_path = pathlib.Path(args.storage) / "ui_settings.json"
    if settings_path.is_file():
        try:
            saved = json.loads(settings_path.read_text(encoding="utf-8"))
        except Exception:
            saved = {}

    chosen_model = args.model or str(saved.get("model") or "nvidia:qwen/qwen4-35b-a3b")
    chosen_workspace = args.workspace or (str(saved["workspace_root"]) if saved.get("workspace_root") and pathlib.Path(str(saved["workspace_root"])).is_dir() else None)
    genui_enabled = bool(saved.get("genui_enabled", False))
    mirage_enabled = bool(args.mirage or saved.get("mirage_enabled", False))
    time_context = bool(saved.get("time_context", True))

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
        enable_adaptation=True,
        enable_automations=True,
        enable_genui=genui_enabled,
        repeat_guard=True,
        mirage_enabled=mirage_enabled,
    )
    ContextCompactor().attach(rt.plugins)
    soul = load_soul()
    instructions = compose_system_prompt(DEFAULT_SYSTEM_PROMPT, soul)
    agent = Agent(
        id="server",
        model=chosen_model,
        instructions=instructions,
        budget=Budget(max_steps=64, max_tokens=None),
    )
    srv = SSEServer(rt, host=args.host, port=args.port, default_agent=agent)
    host, port = await srv.start()
    await rt.automations.start(rt, agent=agent)
    print(f"micro-harness server listening on http://{host}:{port} (model={chosen_model})", flush=True)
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
    parser = argparse.ArgumentParser(prog="micro-harness-server", description="SSE/REST backend for Web UIs and TypeScript TUI")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--model", default=None)
    parser.add_argument("--storage", default="./.micro_harness_data")
    parser.add_argument("--workspace", default=None)
    parser.add_argument("--permission", default="workspace-write")
    parser.add_argument("--coding-tools", action="store_true")
    parser.add_argument("--mirage", action="store_true")
    args = parser.parse_args(argv)
    return asyncio.run(_serve(args))


if __name__ == "__main__":
    raise SystemExit(main())
