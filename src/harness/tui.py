# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/tui.py - Zero-dependency interactive ANSI TUI for testing every `micro-harness` feature.

"""Zero-dependency interactive ANSI TUI for testing every `micro-harness` feature.

Run directly:
    $env:PYTHONPATH="src"
    python -m harness.tui --model nvidia:qwen/qwen4-35b-a3b --storage ./data --coding-tools
"""

from __future__ import annotations

import argparse
import asyncio
import os
import pathlib
import sys
import time
from typing import Any

from .core.agent import Agent
from .core.compaction import ContextCompactor
from .core.credentials import _read_dotenv
from .core.prompts import DEFAULT_SYSTEM_PROMPT
from .core.runtime import Runtime
from .core.types import new_id
from .perception.mirage import ImageInput
from .providers.catalog import list_providers, provider_count


def _enable_ansi() -> bool:
    if os.name == "nt":
        try:
            import ctypes

            kernel32 = ctypes.windll.kernel32
            handle = kernel32.GetStdHandle(-11)  # STD_OUTPUT_HANDLE
            mode = ctypes.c_uint32()
            if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
                kernel32.SetConsoleMode(handle, mode.value | 0x0004)
                return True
        except Exception:
            return False
    return sys.stdout.isatty()


class _Style:
    def __init__(self, enabled: bool) -> None:
        self.on = enabled

    def _w(self, code: str, text: str) -> str:
        return f"\x1b[{code}m{text}\x1b[0m" if self.on else text

    def bold(self, text: str) -> str:
        return self._w("1", text)

    def dim(self, text: str) -> str:
        return self._w("2", text)

    def italic_dim(self, text: str) -> str:
        return self._w("2;3", text)

    def cyan(self, text: str) -> str:
        return self._w("36", text)

    def green(self, text: str) -> str:
        return self._w("32", text)

    def yellow(self, text: str) -> str:
        return self._w("33", text)

    def red(self, text: str) -> str:
        return self._w("31", text)

    def magenta(self, text: str) -> str:
        return self._w("35", text)


HELP_TEXT = """
Commands:
  /help                               Show this help
  /model <provider:model>             Switch model (e.g. nvidia:qwen/qwen4-35b-a3b)
  /providers [query]                  Search 225+ built-in providers
  /permission <mode>                  read-only | workspace-write | full-access
  /permissions [mode|allow|deny|remove] Inspect or update permission mode and rules
  /mirage <on|off>                    Toggle Mirage image pipeline
  /image <path> [prompt]              Analyze a local image via Mirage/direct
  /sessions                           List persisted sessions
  /search <query>                     Cross-session FTS5 search
  /new                                Start a fresh session
  /fork                               Fork current session
  /consolidate                        Consolidate current session memory
  /todos                              Show session checklist
  /export <dir>                       Export portable L1-L3 memory
  /exit                               Quit
""".strip()


class HarnessTUI:
    """Interactive terminal UI consuming live `Runtime.stream()` events."""

    def __init__(
        self,
        runtime: Runtime,
        *,
        model: str = "mock:default",
        session_id: str | None = None,
        use_color: bool | None = None,
    ) -> None:
        self.rt = runtime
        self.model = model
        self.session_id = session_id or new_id("sess")
        self.session_title = "New session"
        self.total_tokens = 0
        self.style = _Style(_enable_ansi() if use_color is None else use_color)
        self.compactor = ContextCompactor()
        self.compactor.attach(self.rt.plugins)
        self.agent = Agent(id="tui", model=self.model, instructions=DEFAULT_SYSTEM_PROMPT)

    def render_banner(self) -> str:
        s = self.style
        mode = str(self.rt.get_permission_policy(self.session_id).mode)
        mirage_state = "on" if self.rt.mirage.enabled else "auto"
        bar = "─" * 68
        lines = [
            s.cyan(bar),
            f" {s.bold('ZeroHarness TUI')}  {s.dim('·')}  {s.green(self.model)}",
            f" {s.dim('session:')} {self.session_id}  {s.dim('title:')} {self.session_title}",
            f" {s.dim('permission:')} {s.yellow(mode)}  {s.dim('mirage:')} {mirage_state}  {s.dim('tokens:')} {self.total_tokens}",
            s.dim(" Type a prompt, or /help for commands."),
            s.cyan(bar),
        ]
        return "\n".join(lines)

    async def run_prompt(self, prompt: str, *, images: list[ImageInput] | None = None) -> None:
        s = self.style
        t0 = time.perf_counter()
        in_thinking = False
        in_output = False

        async for ev in self.rt.stream(
            self.agent,
            prompt,
            session_id=self.session_id,
            images=images,
        ):
            if ev.type == "session.title":
                self.session_title = str(ev.data.get("title", self.session_title))
            elif ev.type == "context.injection":
                if in_thinking:
                    print()
                    in_thinking = False
                src = ev.data.get("source", "context")
                extra = ""
                if src == "mirage":
                    hit = "cached" if ev.data.get("cache_hit") else "fresh"
                    extra = f" · {ev.data.get('image_id', '')} ({hit})"
                elif src == "agent-instructions":
                    files = ", ".join(ev.data.get("files", []))
                    if files:
                        extra = f" · {files}"
                elif src == "time-context":
                    extra = f" · {ev.data.get('time_zone', '')}"
                print(s.magenta(f"  ▸ Context injection · {src}{extra}"))
            elif ev.type == "thinking.delta":
                if not in_thinking:
                    print(s.italic_dim("  thinking: "), end="", flush=True)
                    in_thinking = True
                print(s.italic_dim(ev.data.get("delta", "")), end="", flush=True)
            elif ev.type == "token.delta":
                if in_thinking:
                    print()
                    in_thinking = False
                if not in_output:
                    print(s.green("  ● "), end="", flush=True)
                    in_output = True
                print(ev.data.get("delta", ""), end="", flush=True)
            elif ev.type == "tool.call":
                if in_thinking or in_output:
                    print()
                    in_thinking = in_output = False
                print(s.cyan(f"  ⚙ {ev.data.get('name')} ") + s.dim(str(ev.data.get("args", {}))[:120]))
            elif ev.type == "tool.result":
                ok = ev.data.get("ok")
                tag = s.green("ok") if ok else s.red("err")
                spill = s.yellow(" [spilled]") if ev.data.get("spill_ref") else ""
                print(f"    ↳ {tag} {ev.data.get('name')}{spill}")
            elif ev.type == "todo.updated":
                if in_thinking or in_output:
                    print()
                    in_thinking = in_output = False
                todos = ev.data.get("todos", [])
                print(s.bold(f"  ☐ Todo ({len(todos)}):"))
                for item in todos:
                    st = item.get("status")
                    mark = s.green("x") if st == "completed" else (s.yellow("~") if st == "in_progress" else " ")
                    print(f"    [{mark}] {item.get('content')}")
            elif ev.type == "error":
                if in_thinking or in_output:
                    print()
                    in_thinking = in_output = False
                print(s.red(f"  ✗ error: {ev.data.get('error')}"))
            elif ev.type == "run.end":
                if in_thinking or in_output:
                    print()
                usage = ev.data.get("usage", {})
                tot = int(usage.get("total_tokens", 0))
                self.total_tokens += tot
                dt_ms = (time.perf_counter() - t0) * 1000
                print(
                    s.dim(
                        f"  └─ {ev.data.get('status')} · {dt_ms:.0f}ms · "
                        f"in={usage.get('input_tokens', 0)} out={usage.get('output_tokens', 0)} total={tot}"
                    )
                )

    async def handle_command(self, line: str) -> bool:
        """Handle a slash command. Returns False to exit the TUI loop."""
        s = self.style
        parts = line.split(" ", 2)
        cmd = parts[0].lower()
        arg = line[len(parts[0]) :].strip()

        if cmd in ("/exit", "/quit"):
            return False
        if cmd == "/help":
            print(HELP_TEXT)
            return True
        if cmd == "/model":
            if not arg:
                print(f"Current model: {self.model}")
            else:
                self.model = arg
                self.agent = self.agent.with_model(arg)
                print(s.green(f"Model -> {self.model}"))
            return True
        if cmd == "/providers":
            q = arg.lower()
            ids = [p for p in list_providers() if not q or q in p.lower()]
            print(f"{provider_count()} built-in providers (showing {min(len(ids), 40)} of {len(ids)}):")
            print("  " + ", ".join(ids[:40]))
            return True
        if cmd == "/permission":
            if not arg:
                print(self.rt.get_permission_policy(self.session_id).to_dict())
            else:
                try:
                    pol = await self.rt.set_permission_mode(self.session_id, arg)
                    print(s.yellow(f"Permission -> {pol.mode}"))
                except ValueError as exc:
                    print(s.red(str(exc)))
            return True
        if cmd == "/permissions":
            from .core.commands import execute_slash_command

            result = await execute_slash_command(line, runtime=self.rt, session_id=self.session_id, agent=self.agent)
            print(result.get("output") or result.get("error", "Permission command completed."))
            return True
        if cmd == "/mirage":
            if arg.lower() in ("on", "true", "1", "enable"):
                self.rt.set_mirage_enabled(True)
                print(s.green("Mirage -> enabled (all images routed through Mirage)"))
            elif arg.lower() in ("off", "false", "0", "disable", "auto"):
                self.rt.set_mirage_enabled(False)
                print(s.yellow("Mirage -> auto (direct if vision model, fallback to Mirage)"))
            else:
                print(f"Mirage enabled: {self.rt.mirage.enabled}")
            return True
        if cmd == "/image":
            if not arg:
                print(s.red("Usage: /image <path> [prompt]"))
                return True
            sp = arg.split(" ", 1)
            img_path = pathlib.Path(sp[0].strip('"').strip("'"))
            prompt = sp[1] if len(sp) > 1 else "Describe this image clearly."
            if not img_path.is_file():
                print(s.red(f"File not found: {img_path}"))
                return True
            await self.run_prompt(prompt, images=[ImageInput.from_path(img_path)])
            return True
        if cmd == "/sessions":
            rows = self.rt.list_sessions()
            if not rows:
                print(s.dim("No persisted sessions (pass --storage <dir>)."))
            for r in rows:
                print(f"  {s.cyan(r['session_id'])}  {s.dim(r['agent_id'])}  {r['summary'][:50]}")
            return True
        if cmd == "/search":
            if self.rt.memory is None:
                print(s.dim("Pass --storage <dir> to enable cross-session FTS5 search."))
                return True
            hits = self.rt.memory.search_sessions(arg)
            if not hits:
                print(s.dim("No matches."))
            for h in hits:
                print(f"  {s.cyan(h['session_id'])} ({h['role']}): {h['snippet']}")
            return True
        if cmd == "/new":
            self.session_id = new_id("sess")
            self.session_title = "New session"
            print(s.green(f"New session -> {self.session_id}"))
            return True
        if cmd == "/fork":
            if self.rt.memory is None:
                print(s.dim("Pass --storage <dir> to fork sessions."))
                return True
            fid = self.rt.fork_session(self.session_id)
            self.session_id = fid
            print(s.green(f"Forked -> {fid}"))
            return True
        if cmd == "/consolidate":
            rep = await self.rt.consolidate(self.agent, session_id=self.session_id)
            if rep is None:
                print(s.dim("Pass --storage <dir> to consolidate memory."))
            else:
                print(s.green(f"Consolidated ({rep.mode}): ep={rep.episodes_added} ent={rep.entities_added} rel={rep.relations_added}"))
            return True
        if cmd == "/todos":
            if self.rt.todos is None:
                print(s.dim("Todos disabled."))
                return True
            for it in self.rt.todos.as_dicts(self.session_id):
                mark = "x" if it["status"] == "completed" else ("~" if it["status"] == "in_progress" else " ")
                print(f"  [{mark}] {it['content']}")
            return True
        if cmd == "/export":
            if self.rt.memory is None or not arg:
                print(s.red("Usage: /export <dir> (requires --storage)"))
                return True
            out = self.rt.memory.export(arg)
            print(s.green(f"Exported memory -> {out}"))
            return True

        print(s.red(f"Unknown command: {cmd} (try /help)"))
        return True

    async def loop(self) -> int:
        print(self.render_banner())
        while True:
            try:
                line = await asyncio.to_thread(input, f"\n{self.style.bold('>')} ")
            except (EOFError, KeyboardInterrupt):
                print()
                break
            text = line.strip()
            if not text:
                continue
            if text.startswith("/"):
                keep = await self.handle_command(text)
                if not keep:
                    break
            else:
                await self.run_prompt(text)
        return 0


def _load_local_env() -> None:
    for candidate in (pathlib.Path.cwd() / ".env", pathlib.Path(__file__).resolve().parents[2] / ".env"):
        for k, v in _read_dotenv(candidate).items():
            os.environ.setdefault(k, v)


def main(argv: list[str] | None = None) -> int:
    _load_local_env()
    parser = argparse.ArgumentParser(prog="zeroharness-tui", description="Interactive TUI for ZeroHarness")
    parser.add_argument("--model", default="nvidia:qwen/qwen4-35b-a3b", help="Model spec (e.g. nvidia:qwen/qwen4-35b-a3b)")
    from .core.paths import default_storage_dir

    parser.add_argument("--storage", default=str(default_storage_dir()), help="Directory for persistent SQLite memory")
    parser.add_argument("--workspace", default=None, help="Workspace root directory")
    parser.add_argument("--session", default=None, help="Session ID to resume or create")
    parser.add_argument("--permission", default="workspace-write", help="read-only | workspace-write | full-access")
    parser.add_argument(
        "--coding-tools",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Enable built-in fs/shell coding tools (enabled by default; use --no-coding-tools to disable)",
    )
    parser.add_argument("--mirage", action="store_true", help="Always route images through Mirage")
    parser.add_argument("--no-color", action="store_true", help="Disable ANSI colors")
    args = parser.parse_args(argv)

    rt = Runtime(
        storage=args.storage,
        workspace_root=args.workspace,
        permission_mode=args.permission,
        time_context=True,
        agent_instructions=True,
        enable_todo=True,
        enable_coding_tools=args.coding_tools,
        repeat_guard=True,
        mirage_enabled=args.mirage,
    )
    tui = HarnessTUI(rt, model=args.model, session_id=args.session, use_color=False if args.no_color else None)
    try:
        return asyncio.run(tui.loop())
    finally:
        rt.close()


if __name__ == "__main__":
    raise SystemExit(main())
