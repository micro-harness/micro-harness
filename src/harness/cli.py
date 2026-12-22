# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/cli.py - Minimal terminal CLI and interactive TUI chat mode consuming live SSE events.

"""Minimal terminal CLI and interactive TUI chat mode consuming live SSE events."""

from __future__ import annotations

import argparse
import asyncio
import sys

from .core.agent import Agent
from .core.compaction import ContextCompactor
from .core.prompts import DEFAULT_SYSTEM_PROMPT
from .core.runtime import Runtime
from .core.types import new_id


async def _run_turn(rt: Runtime, agent: Agent, prompt: str, *, session_id: str) -> None:
    async for ev in rt.stream(agent, prompt, session_id=session_id):
        if ev.type == "context.injection":
            src = ev.data.get("source", "context")
            sys.stderr.write(f"[context-injection · {src}]\n")
        elif ev.type == "todo.updated":
            todos = ev.data.get("todos", [])
            sys.stderr.write(f"[todo] {len(todos)} items\n")
            for item in todos:
                mark = "x" if item.get("status") == "completed" else ("~" if item.get("status") == "in_progress" else " ")
                sys.stderr.write(f"  [{mark}] {item.get('content')}\n")
        elif ev.type == "token.delta":
            sys.stdout.write(ev.data.get("delta", ""))
            sys.stdout.flush()
        elif ev.type == "tool.call":
            sys.stderr.write(f"\n[tool:call] {ev.data.get('name')}({ev.data.get('args')})\n")
        elif ev.type == "tool.result":
            ok = "ok" if ev.data.get("ok") else "err"
            sys.stderr.write(f"[tool:{ok}] {ev.data.get('name')}\n")
        elif ev.type == "run.end":
            usage = ev.data.get("usage", {})
            sys.stdout.write("\n")
            sys.stderr.write(f"[done] session={ev.session_id} tokens={usage.get('total_tokens', 0)}\n")


async def _chat_loop(rt: Runtime, agent: Agent, *, session_id: str) -> int:
    compactor = ContextCompactor()
    compactor.attach(rt.plugins)
    print(f"micro-harness interactive TUI (session={session_id}, model={agent.model})")
    print("Commands: /permission <mode> | /sessions | /consolidate | /exit")
    while True:
        try:
            line = await asyncio.to_thread(input, "\n> ")
        except (EOFError, KeyboardInterrupt):
            print()
            break
        text = line.strip()
        if not text:
            continue
        if text in ("/exit", "/quit"):
            break
        if text.startswith("/permission "):
            mode = text.split(" ", 1)[1].strip()
            try:
                pol = await rt.set_permission_mode(session_id, mode)
                print(f"permission -> {pol.mode}")
            except ValueError as exc:
                print(f"error: {exc}")
            continue
        if text == "/sessions":
            for s in rt.list_sessions():
                print(f"- {s['session_id']} ({s['agent_id']}) {s['summary'][:60]}")
            continue
        if text == "/consolidate":
            rep = await rt.consolidate(agent, session_id=session_id)
            print(f"consolidated: {rep.mode} ep={rep.episodes_added} ent={rep.entities_added} rel={rep.relations_added}" if rep else "no storage configured")
            continue
        await _run_turn(rt, agent, text, session_id=session_id)
    return 0


async def _entry(args: argparse.Namespace) -> int:
    rt = Runtime(
        storage=args.storage,
        permission_mode=args.permission,
        time_context=True,
        agent_instructions=True,
        enable_todo=True,
        enable_coding_tools=args.coding_tools,
        repeat_guard=True,
    )
    agent = Agent(id="cli", model=args.model, instructions=DEFAULT_SYSTEM_PROMPT)
    sid = args.session or new_id("sess")
    try:
        if args.tui or not args.prompt:
            from .tui import HarnessTUI

            tui = HarnessTUI(rt, model=args.model, session_id=sid)
            return await tui.loop()
        await _run_turn(rt, agent, args.prompt, session_id=sid)
        return 0
    finally:
        rt.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="micro-harness", description="Lightweight memory-native agent runtime CLI")
    parser.add_argument("prompt", nargs="?", default="", help="Prompt to run (omit for interactive TUI)")
    parser.add_argument("--tui", action="store_true", help="Start interactive TUI chat loop")
    parser.add_argument("--model", default="mock:default", help="Model spec like nvidia:qwen/qwen4-35b-a3b")
    parser.add_argument("--storage", default=None, help="Directory for persistent SQLite memory")
    parser.add_argument("--session", default=None, help="Session ID to resume or create")
    parser.add_argument("--permission", default="workspace-write", help="read-only | workspace-write | full-access")
    parser.add_argument("--coding-tools", action="store_true", help="Enable built-in fs and shell tools")
    args = parser.parse_args(argv)
    return asyncio.run(_entry(args))


if __name__ == "__main__":
    raise SystemExit(main())
