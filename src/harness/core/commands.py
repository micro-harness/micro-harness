# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/core/commands.py - Unified slash command engine for server, Web UI, and TUI.

"""Built-in slash command engine (`/compact`, `/context`, `/diff`, `/doctor`, `/btw`, etc.)."""

from __future__ import annotations

import json
import pathlib
import shutil
import subprocess
import time
from typing import Any

from .compaction import ContextCompactor, get_effective_context_window_size, calculate_token_warning_state
from .context import estimate_tokens, get_git_status
from .instructions import AgentInstructionsPlugin
from .settings import SettingsManager
from .skills import SkillRegistry
from .types import Message, Role, new_id


COMMAND_CATALOG: tuple[dict[str, str], ...] = (
    {"cmd": "/help", "desc": "Show help and available commands"},
    {"cmd": "/permissions", "desc": "Show the active permission mode and configured rules"},
    {"cmd": "/compact", "desc": "Compact conversation history into a structured summary"},
    {"cmd": "/context", "desc": "Show live context token breakdown and cache budget"},
    {"cmd": "/btw", "desc": "Ask an ephemeral side-question without altering session history"},
    {"cmd": "/diff", "desc": "Show git status and diff of current workspace changes"},
    {"cmd": "/cost", "desc": "Show session token and cache usage summary"},
    {"cmd": "/doctor", "desc": "Run environment, shell, browser, LSP, and provider diagnostics"},
    {"cmd": "/add-dir", "desc": "Grant read/write access to an additional directory"},
    {"cmd": "/export", "desc": "Export current session transcript as Markdown"},
    {"cmd": "/rename", "desc": "Rename the current session title"},
    {"cmd": "/branch", "desc": "Fork the current session into a new branch session"},
    {"cmd": "/memory", "desc": "Inspect MEMORY.md and project instruction files"},
    {"cmd": "/skills", "desc": "List loaded skills and their sources"},
    {"cmd": "/agents", "desc": "List built-in subagent presets and active subagents"},
    {"cmd": "/output-style", "desc": "View or set output style (default | concise | explanatory)"},
    {"cmd": "/init", "desc": "Generate an AGENTS.md project guide for this repository"},
    {"cmd": "/review", "desc": "Run a code review on uncommitted changes"},
    {"cmd": "/security-review", "desc": "Run a security review on uncommitted changes"},
    {"cmd": "/commit", "desc": "Review diff and create a clean git commit"},
)


async def execute_slash_command(
    raw_command: str,
    *,
    runtime: Any,
    session_id: str,
    agent: Any = None,
) -> dict[str, Any]:
    """Execute a slash command and return structured UI/CLI output."""
    text = (raw_command or "").strip()
    if not text.startswith("/"):
        return {"ok": False, "error": "Slash command must start with '/'."}
    parts = text.split(None, 1)
    cmd = parts[0].lower()
    arg = parts[1].strip() if len(parts) > 1 else ""

    ws = getattr(runtime, "_workspace_root", None)
    storage = getattr(runtime, "_storage_path", None)
    mem_mgr = getattr(runtime, "_memory_manager", None)
    settings = SettingsManager(storage_dir=storage, workspace_root=ws)

    if cmd == "/help":
        lines = [f"{item['cmd']}: {item['desc']}" for item in COMMAND_CATALOG]
        return {"ok": True, "command": cmd, "output": "Available commands:\n" + "\n".join(lines)}

    if cmd == "/permissions":
        if arg:
            operation, _, value = arg.partition(" ")
            operation = operation.lower()
            value = value.strip()
            if operation == "mode":
                if not value:
                    return {"ok": False, "error": "Usage: /permissions mode <read-only|workspace-write|full-access>"}
                try:
                    policy = await runtime.set_permission_mode(session_id, value)
                except ValueError as exc:
                    return {"ok": False, "error": str(exc)}
                return {"ok": True, "command": cmd, "output": f"Permission mode set to: {policy.mode.value}"}

            remove = operation == "remove"
            if remove:
                kind, _, value = value.partition(" ")
                kind = kind.lower()
                value = value.strip()
            else:
                kind = operation
            if kind not in ("allow", "deny") or not value:
                return {
                    "ok": False,
                    "error": "Usage: /permissions [mode <read-only|workspace-write|full-access> | allow <rule> | deny <rule> | remove <allow|deny> <rule>]",
                }
            try:
                rules = settings.update_permission_rule(kind, value, remove=remove)
            except (OSError, ValueError) as exc:
                return {"ok": False, "error": f"Could not update permission rules: {exc}"}
            action = "Removed" if remove else "Added"
            return {
                "ok": True,
                "command": cmd,
                "output": f"{action} {kind} rule: {value}\n{kind.title()} rules: {', '.join(rules) or '(none)'}",
            }

        policy = runtime.get_permission_policy(session_id)
        permissions = settings.data.get("permissions", {})
        allow = permissions.get("allow", []) if isinstance(permissions, dict) else []
        deny = permissions.get("deny", []) if isinstance(permissions, dict) else []
        details = policy.to_dict()
        lines = [
            f"Mode: {details['label']} ({details['mode']})",
            f"Workspace: {details['workspace_root']}",
            f"Additional writable directories: {', '.join(details['additional_writable_roots']) or '(none)'}",
            "Allow rules: " + (", ".join(str(rule) for rule in allow) if allow else "(none)"),
            "Deny rules: " + (", ".join(str(rule) for rule in deny) if deny else "(none)"),
            "Manage with: /permissions mode <read-only|workspace-write|full-access>, /permissions allow <rule>, /permissions deny <rule>, /permissions remove <allow|deny> <rule>",
        ]
        return {"ok": True, "command": cmd, "output": "\n".join(lines)}

    if cmd == "/rename":
        if not arg:
            return {"ok": False, "error": "Usage: /rename <new title>"}
        if mem_mgr is not None:
            mem_mgr.set_session_summary(session_id=session_id, summary=arg)
        return {"ok": True, "command": cmd, "title": arg, "output": f"Session renamed to: {arg}"}

    if cmd == "/branch":
        if mem_mgr is None:
            return {"ok": False, "error": "Session storage is disabled."}
        new_sid = f"sess_{new_id()}"
        msgs = mem_mgr.recent_session_messages(session_id=session_id, limit=200)
        scoped = mem_mgr.scope(agent_id=getattr(agent, "id", "default"), session_id=new_sid)
        scoped.ensure_session()
        for m in msgs:
            scoped.append_session_message(m)
        mem_mgr.set_session_summary(session_id=new_sid, summary=f"Branch of {session_id}")
        return {"ok": True, "command": cmd, "new_session_id": new_sid, "output": f"Branched {len(msgs)} messages into {new_sid}"}

    if cmd == "/add-dir":
        if not arg:
            return {"ok": True, "command": cmd, "output": f"Additional directories: {settings.additional_directories()}"}
        cand = pathlib.Path(arg)
        if not cand.is_dir():
            return {"ok": False, "error": f"Directory does not exist: {arg}"}
        added = settings.add_directory(str(cand))
        pol = runtime.get_permission_policy(session_id)
        pol.register_writable_root(added)
        return {"ok": True, "command": cmd, "output": f"Added directory: {added}"}

    if cmd == "/output-style":
        if not arg:
            return {"ok": True, "command": cmd, "output": f"Current outputStyle: {settings.output_style()}"}
        style = arg.lower()
        if style not in ("default", "concise", "explanatory"):
            return {"ok": False, "error": "Valid styles: default, concise, explanatory"}
        settings.save_project_patch({"outputStyle": style})
        return {"ok": True, "command": cmd, "output": f"outputStyle set to: {style}"}

    if cmd == "/diff":
        if ws is None:
            return {"ok": False, "error": "No workspace directory active."}
        proc = subprocess.run(["git", "--no-optional-locks", "status", "--short"], cwd=str(ws), capture_output=True, text=True, errors="replace")
        diff_p = subprocess.run(["git", "--no-optional-locks", "diff", "--stat"], cwd=str(ws), capture_output=True, text=True, errors="replace")
        diff_full = subprocess.run(["git", "--no-optional-locks", "diff"], cwd=str(ws), capture_output=True, text=True, errors="replace")
        body = (
            f"### Git Status\n```\n{proc.stdout.strip() or '(clean)'}\n```\n\n"
            f"### Diff Stat\n```\n{diff_p.stdout.strip() or '(no unstaged diff)'}\n```\n"
        )
        if diff_full.stdout.strip():
            body += f"\n### Diff Preview\n```diff\n{diff_full.stdout.strip()[:4000]}\n```"
        return {"ok": True, "command": cmd, "output": body}

    if cmd == "/cost":
        events = runtime.event_bus.replay_since(0, session_id=session_id)
        in_tok = out_tok = cached_tok = steps = 0
        total_cost = 0.0
        for ev in events:
            if ev.type == "step.end":
                steps += 1
                u = ev.data.get("usage") or {}
                in_tok += int(u.get("input_tokens") or 0)
                out_tok += int(u.get("output_tokens") or 0)
                cached_tok += int(u.get("cached_tokens") or 0)
                total_cost += float(u.get("cost_usd") or 0.0)
        return {
            "ok": True,
            "command": cmd,
            "output": (
                f"Session `{session_id}`: {steps} steps | "
                f"input={in_tok:,} | cached={cached_tok:,} | output={out_tok:,} | cost=${total_cost:.4f}"
            ),
        }

    if cmd == "/context":
        msgs = mem_mgr.recent_session_messages(session_id=session_id, limit=200) if mem_mgr is not None else []
        msg_tok = sum(estimate_tokens(m.content) for m in msgs)
        model_spec = runtime.get_active_model_override(session_id) or (str(agent.model) if agent is not None else "mock:default")
        from ..providers.catalog import resolve_context_window

        prov_id, _, mid = model_spec.partition(":")
        ctx_win = resolve_context_window(prov_id, mid or model_spec)
        eff = get_effective_context_window_size(ctx_win)
        warn = calculate_token_warning_state(msg_tok, eff)
        git_st = get_git_status(ws)
        return {
            "ok": True,
            "command": cmd,
            "output": (
                f"Model: `{model_spec}` | Window: {ctx_win:,} (effective {eff:,})\n"
                f"Messages: {len(msgs)} (~{msg_tok:,} tokens) | Free before auto-compact: {warn['percent_left']}%\n"
                f"Git context: {'yes' if git_st else 'no'} | outputStyle: `{settings.output_style()}`"
            ),
        }

    if cmd == "/compact":
        if mem_mgr is None:
            return {"ok": False, "error": "Session storage is disabled."}
        msgs = mem_mgr.recent_session_messages(session_id=session_id, limit=200)
        comp = ContextCompactor(max_tokens=1, keep_recent=4, summary_chars=1600)
        compacted = comp.compact(msgs)
        if len(compacted) == len(msgs):
            return {"ok": True, "command": cmd, "output": f"Nothing to compact ({len(msgs)} messages)."}
        mem_mgr.revert_to_user_turn(session_id=session_id, user_turn_index=0)
        scoped = mem_mgr.scope(agent_id=getattr(agent, "id", "default"), session_id=session_id)
        for m in compacted:
            scoped.append_session_message(m)
        return {"ok": True, "command": cmd, "output": f"Compacted {len(msgs)} messages down to {len(compacted)} (focus={arg or 'general'})."}

    if cmd == "/doctor":
        from ..tools.shell import find_git_bash
        from ..tools.browser import find_browser_binary

        bash_p = find_git_bash() or shutil.which("bash") or "missing"
        browser_p = find_browser_binary() or "missing"
        pyright_p = shutil.which("pyright-langserver") or "not installed"
        ts_lsp_p = shutil.which("typescript-language-server") or "not installed"
        db_ok = bool(storage and (storage / "memory.db").is_file())
        out = (
            "### micro-harness Doctor\n"
            f"- Shell: `{bash_p}`\n"
            f"- Browser CDP: `{browser_p}`\n"
            f"- LSP (Python / TS): `{pyright_p}` / `{ts_lsp_p}`\n"
            f"- Session DB: `{'ok' if db_ok else 'in-memory'}`\n"
            f"- Additional dirs: `{settings.additional_directories()}`"
        )
        return {"ok": True, "command": cmd, "output": out}

    if cmd == "/export":
        msgs = mem_mgr.recent_session_messages(session_id=session_id, limit=200) if mem_mgr is not None else []
        lines = [f"# Session `{session_id}`\n"]
        for m in msgs:
            lines.append(f"## {m.role}\n\n{m.content}\n")
        md = "\n".join(lines)
        if ws is not None:
            out_path = pathlib.Path(ws) / f"{session_id}.md"
            out_path.write_text(md, encoding="utf-8")
            return {"ok": True, "command": cmd, "output": f"Exported {len(msgs)} messages to `{out_path}`"}
        return {"ok": True, "command": cmd, "output": md[:4000]}

    if cmd == "/memory":
        from ..tools.memory_tools import load_auto_memory_context

        mem_ctx = load_auto_memory_context(storage_dir=storage, workspace_root=ws)
        inst = AgentInstructionsPlugin().load(ws) if ws is not None else None
        inst_files = inst.get("files", []) if inst else []
        return {
            "ok": True,
            "command": cmd,
            "output": f"Instruction files: `{inst_files}`\n\n{mem_ctx or '(MEMORY.md is empty)'}",
        }

    if cmd == "/skills":
        dirs: list[pathlib.Path] = []
        if ws is not None:
            for rel in (".mh/skills", ".claude/skills", ".agents/skills", "skills"):
                if (ws / rel).is_dir():
                    dirs.append(ws / rel)
        for plug in runtime.extensions.plugins.values():
            if plug.enabled and plug.path and pathlib.Path(plug.path).is_dir():
                dirs.append(pathlib.Path(plug.path))
        reg = SkillRegistry(dirs)
        items = [f"- `{s.name}`: {s.description[:80]}" for s in reg.list()[:40]]
        return {"ok": True, "command": cmd, "output": f"Loaded {len(reg.list())} skills:\n" + ("\n".join(items) if items else "(none)")}

    if cmd == "/agents":
        from ..swarm.delegation import BUILTIN_AGENT_PRESETS

        lines = [f"- `{k}`: {v}" for k, v in BUILTIN_AGENT_PRESETS.items()]
        return {"ok": True, "command": cmd, "output": "Built-in agent presets:\n" + "\n".join(lines)}

    if cmd == "/btw":
        if not arg:
            return {"ok": False, "error": "Usage: /btw <side question>"}
        if agent is None:
            return {"ok": False, "error": "No active agent available."}
        model_spec = runtime.get_active_model_override(session_id)
        prov = runtime._resolve_provider(model_spec) if model_spec else agent.model
        msgs = [
            Message(role=Role.SYSTEM, content="Answer the user's brief side question concisely without running tools."),
            Message(role=Role.USER, content=arg),
        ]
        chunks: list[str] = []
        async for ch in prov.stream(msgs, tools=None):
            if ch.delta:
                chunks.append(ch.delta)
        return {"ok": True, "command": cmd, "ephemeral": True, "output": "".join(chunks) or "(no response)"}

    # Prompt-expanding workflow commands (/init, /review, /security-review, /commit)
    workflows = {
        "/init": "Inspect this repository structure, test runner, and conventions, then write a concise `AGENTS.md` at the workspace root.",
        "/review": "Run `git diff` and `git status`, inspect changed files, and give a severity-ordered code review with exact `file:line` references.",
        "/security-review": "Audit uncommitted changes and reachable endpoints/inputs for security vulnerabilities with exact `file:line` references.",
        "/commit": "Inspect `git status` and `git diff`, stage the intended changes, and create a clean, accurate git commit.",
    }
    if cmd in workflows:
        return {"ok": True, "command": cmd, "run_prompt": workflows[cmd] + (f"\nFocus: {arg}" if arg else "")}

    return {"ok": False, "error": f"Unknown command: {cmd}"}
