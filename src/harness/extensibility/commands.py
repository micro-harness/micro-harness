# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/extensibility/commands.py - Unified slash command engine for server, Web UI, and TUI.

"""Built-in slash command engine (`/compact`, `/context`, `/diff`, `/doctor`, `/btw`, etc.)."""

from __future__ import annotations

import json
import pathlib
import shutil
import subprocess
import time
from typing import Any

from ..context.compaction import ContextCompactor, get_effective_context_window_size, calculate_token_warning_state
from ..context.context import estimate_tokens, get_git_status
from ..context.instructions import AgentInstructionsPlugin
from ..core.settings import SettingsManager
from .skills import SkillRegistry
from ..core.types import Message, Role, new_id


COMMAND_CATALOG: tuple[dict[str, str], ...] = (
    {"cmd": "/help", "desc": "Show help and available commands"},
    {"cmd": "/permissions", "desc": "Show the active permission mode and configured rules"},
    {"cmd": "/plan", "desc": "Enter read-only Plan Mode (or `/plan exit` to return to workspace-write)"},
    {"cmd": "/compact", "desc": "Compact conversation history into a structured summary"},
    {"cmd": "/context", "desc": "Show live context token breakdown and cache budget"},
    {"cmd": "/btw", "desc": "Ask an ephemeral side-question without altering session history"},
    {"cmd": "/loop", "desc": "Repeat a prompt or command on an interval (e.g. /loop 5m /foo)"},
    {"cmd": "/oauth", "desc": "Connect or check OAuth providers (github_copilot | openai_chatgpt)"},
    {"cmd": "/diff", "desc": "Show git status and diff of current workspace changes"},
    {"cmd": "/cost", "desc": "Show session token and cache usage summary"},
    {"cmd": "/doctor", "desc": "Run environment, shell, browser, LSP, and provider diagnostics"},
    {"cmd": "/add-dir", "desc": "Grant read/write access to an additional directory"},
    {"cmd": "/export", "desc": "Export current session transcript as Markdown"},
    {"cmd": "/rename", "desc": "Rename the current session title"},
    {"cmd": "/branch", "desc": "Fork the current session into a new branch session"},
    {"cmd": "/memory", "desc": "Inspect MEMORY.md and project instruction files"},
    {"cmd": "/session-memory", "desc": "Inspect or update rolling 10-section session memory"},
    {"cmd": "/dream", "desc": "Run 4-phase reflective memory consolidation (Dream)"},
    {"cmd": "/skills", "desc": "List loaded skills and their sources"},
    {"cmd": "/plugin", "desc": "Manage plugins & marketplaces (marketplace add | install | list | remove | enable | disable)"},
    {"cmd": "/agents", "desc": "List built-in subagent presets and active subagents"},
    {"cmd": "/output-style", "desc": "View or set output style (built-in or .zeroharness/output-styles/*.md)"},
    {"cmd": "/stats", "desc": "Show session statistics (turns, tokens, cache hit rate, tools)"},
    {"cmd": "/files", "desc": "List files read, written, or edited in this session"},
    {"cmd": "/tag", "desc": "Assign a searchable tag to the current session"},
    {"cmd": "/copy", "desc": "Copy the last assistant response text"},
    {"cmd": "/resume", "desc": "Search and resume past sessions by tag, title, or transcript"},
    {"cmd": "/coordinator", "desc": "Toggle multi-agent Coordinator Mode (on | off)"},
    {"cmd": "/cache", "desc": "Show prompt cache break telemetry for this session"},
    {"cmd": "/magic-docs", "desc": "List or update tracked `# MAGIC DOC:` files"},
    {"cmd": "/init", "desc": "Generate an AGENTS.md project guide for this repository"},
    {"cmd": "/review", "desc": "Run a structured code review on uncommitted changes or PR"},
    {"cmd": "/security-review", "desc": "Run a high-confidence security review on pending changes"},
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

    if cmd == "/plan":
        from ..core.types import StreamEvent

        if arg.lower() in ("exit", "off", "stop"):
            await runtime.set_permission_mode(session_id, "workspace-write")
            await runtime.event_bus.emit(
                StreamEvent(type="plan.mode", run_id="", agent_id="", session_id=session_id, data={"active": False}, durable=True)
            )
            return {"ok": True, "command": cmd, "output": "Exited Plan Mode (permission mode: workspace-write)."}
        await runtime.set_permission_mode(session_id, "read-only")
        await runtime.event_bus.emit(
            StreamEvent(type="plan.mode", run_id="", agent_id="", session_id=session_id, data={"active": True}, durable=True)
        )
        if arg:
            return {
                "ok": True,
                "command": cmd,
                "run_prompt": (
                    "[PLAN MODE ACTIVE - Read-only] Explore the codebase using non-mutating tools only, "
                    "design a concrete step-by-step plan, and call `exit_plan_mode(plan_summary=...)` for approval "
                    f"before editing anything.\nTask: {arg}"
                ),
            }
        return {"ok": True, "command": cmd, "output": "Entered Plan Mode (read-only). Use `/plan exit` to leave."}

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
        from ..context.output_styles import load_output_styles

        styles = load_output_styles(ws)
        if not arg:
            cur = settings.output_style()
            listing = "\n".join(f"- `{s.name}` ({s.source}): {s.description}" for s in styles.values())
            return {"ok": True, "command": cmd, "output": f"Current outputStyle: `{cur}`\n\nAvailable styles:\n{listing}"}
        style = arg.lower()
        if style not in styles:
            return {"ok": False, "error": f"Unknown style `{style}`. Available: {', '.join(sorted(styles.keys()))}"}
        settings.save_project_patch({"outputStyle": style})
        return {"ok": True, "command": cmd, "output": f"outputStyle set to: `{style}` ({styles[style].source})"}

    if cmd == "/diff":
        if ws is None:
            return {"ok": False, "error": "No workspace directory active."}
        from ..core.subproc import win_no_window_kwargs

        nw = win_no_window_kwargs()
        proc = subprocess.run(["git", "--no-optional-locks", "status", "--short"], cwd=str(ws), capture_output=True, text=True, errors="replace", **nw)
        diff_p = subprocess.run(["git", "--no-optional-locks", "diff", "--stat"], cwd=str(ws), capture_output=True, text=True, errors="replace", **nw)
        diff_full = subprocess.run(["git", "--no-optional-locks", "diff"], cwd=str(ws), capture_output=True, text=True, errors="replace", **nw)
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
        from ..context.context_inspect import analyze_context_usage, format_context_markdown
        from ..providers.catalog import resolve_context_window

        model_spec = runtime.get_active_model_override(session_id) or (str(agent.model) if agent is not None else "mock:default")
        prov_id, _, mid = model_spec.partition(":")
        ctx_win = resolve_context_window(prov_id, mid or model_spec) or 128_000
        report = analyze_context_usage(runtime, session_id=session_id, model_id=model_spec, max_tokens=ctx_win)
        return {"ok": True, "command": cmd, "output": format_context_markdown(report)}

    if cmd == "/session-memory":
        from ..services.session_memory import is_session_memory_empty, load_session_memory, update_session_memory

        if arg.lower() == "update" and mem_mgr is not None:
            msgs = mem_mgr.recent_session_messages(session_id=session_id, limit=40)
            model_spec = runtime.get_active_model_override(session_id) or (str(agent.model) if agent is not None else "mock:default")
            prov = runtime._resolve_provider(model_spec)
            updated = await update_session_memory(prov, msgs, storage_dir=storage, session_id=session_id)
            return {
                "ok": True,
                "command": cmd,
                "output": updated or "(no session memory changes generated)",
            }
        current = load_session_memory(storage, session_id)
        if is_session_memory_empty(current):
            return {"ok": True, "command": cmd, "output": "(session memory is empty — run `/session-memory update` to extract notes)"}
        return {"ok": True, "command": cmd, "output": current}

    if cmd == "/dream":
        from ..services.auto_dream import run_auto_dream

        if agent is None:
            return {"ok": False, "error": "No active agent configured for /dream consolidation."}
        res = await run_auto_dream(runtime, session_id=session_id, agent=agent, extra=arg)
        if res.get("skipped"):
            return {"ok": True, "command": cmd, "output": "Memory consolidation skipped (another dream pass is already active)."}
        return {"ok": True, "command": cmd, "output": str(res.get("summary") or "Memory consolidation complete.")}

    if cmd == "/compact":
        from ..context.compaction import session_memory_compact
        from ..services.session_memory import is_session_memory_empty, load_session_memory

        if mem_mgr is None:
            return {"ok": False, "error": "Session storage is disabled."}
        msgs = mem_mgr.recent_session_messages(session_id=session_id, limit=200)
        sm_text = load_session_memory(storage, session_id)
        compacted = None
        used_sm = False
        if not arg and not is_session_memory_empty(sm_text):
            compacted = session_memory_compact(msgs, sm_text)
            used_sm = compacted is not None
        if compacted is None:
            comp = ContextCompactor(max_tokens=1, keep_recent=4, summary_chars=1600)
            compacted = comp.compact(msgs)
        if len(compacted) == len(msgs):
            return {"ok": True, "command": cmd, "output": f"Nothing to compact ({len(msgs)} messages)."}
        mem_mgr.revert_to_user_turn(session_id=session_id, user_turn_index=0)
        scoped = mem_mgr.scope(agent_id=getattr(agent, "id", "default"), session_id=session_id)
        for m in compacted:
            scoped.append_session_message(m)
        mode_note = "SessionMemory instant compact" if used_sm else f"focus={arg or 'general'}"
        return {"ok": True, "command": cmd, "output": f"Compacted {len(msgs)} messages down to {len(compacted)} ({mode_note})."}

    if cmd == "/doctor":
        from ..tools.shell import find_git_bash
        from ..tools.browser import find_browser_binary

        bash_p = find_git_bash() or shutil.which("bash") or "missing"
        browser_p = find_browser_binary() or "missing"
        pyright_p = shutil.which("pyright-langserver") or "not installed"
        ts_lsp_p = shutil.which("typescript-language-server") or "not installed"
        db_ok = bool(storage and (storage / "memory.db").is_file())
        out = (
            "### ZeroHarness Doctor\n"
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
        reg = runtime.get_skill_registry() if hasattr(runtime, "get_skill_registry") else SkillRegistry()
        all_skills = reg.list()
        items = [f"- `/{s.slash_name}`: {s.description[:80]}" for s in all_skills[:60]]
        return {"ok": True, "command": cmd, "output": f"Loaded {len(all_skills)} skills:\n" + ("\n".join(items) if items else "(none)")}

    if cmd == "/plugin":
        ext = getattr(runtime, "extensions", None)
        if ext is None:
            return {"ok": False, "error": "Extensions manager is not enabled."}
        sub, _, rest = arg.partition(" ")
        sub = sub.lower().strip()
        rest = rest.strip()
        try:
            if not sub or sub == "list":
                plugs = list(ext.plugins.values())
                if not plugs:
                    return {
                        "ok": True,
                        "command": cmd,
                        "output": "No plugins installed.\nTry `/plugin marketplace add <owner/repo>` then `/plugin install <plugin>@<marketplace>`.",
                    }
                lines = [
                    f"- `{p.name}` ({'enabled' if p.enabled else 'disabled'}, {len(p.skills)} skills, {len(p.mcp_servers)} MCPs)"
                    + (f" from `{p.marketplace}`" if p.marketplace else "")
                    for p in plugs
                ]
                return {"ok": True, "command": cmd, "output": f"Installed plugins ({len(plugs)}):\n" + "\n".join(lines)}

            if sub == "marketplace":
                msub, _, mrest = rest.partition(" ")
                msub = msub.lower().strip()
                mrest = mrest.strip()
                if msub == "add":
                    if not mrest:
                        return {"ok": False, "error": "Usage: /plugin marketplace add <owner/repo | url | path>"}
                    mrec = ext.add_marketplace(mrest)
                    pnames = ", ".join(f"`{p.get('name')}`" for p in mrec.plugins if p.get("name")) or "(none)"
                    return {
                        "ok": True,
                        "command": cmd,
                        "marketplace": mrec.to_dict(),
                        "output": f"Added marketplace: `{mrec.name}` ({len(mrec.plugins)} plugin(s): {pnames})\nInstall with: `/plugin install <plugin>@{mrec.name}`",
                    }
                if msub in ("", "list"):
                    mps = list(ext.marketplaces.values())
                    if not mps:
                        return {"ok": True, "command": cmd, "output": "No marketplaces configured."}
                    lines = [
                        f"- `{m.name}` ({len(m.plugins)} plugin(s)): " + (", ".join(str(p.get("name") or "") for p in m.plugins) or "(none)")
                        for m in mps
                    ]
                    return {"ok": True, "command": cmd, "output": "Marketplaces:\n" + "\n".join(lines)}
                if msub in ("remove", "rm", "delete"):
                    if not mrest:
                        return {"ok": False, "error": "Usage: /plugin marketplace remove <name>"}
                    ext.remove_marketplace(mrest)
                    return {"ok": True, "command": cmd, "output": f"Removed marketplace: `{mrest}`"}
                if msub == "update":
                    updated = ext.update_marketplace(mrest)
                    names = ", ".join(f"`{m.name}`" for m in updated) or "(none)"
                    return {"ok": True, "command": cmd, "output": f"Updated marketplace(s): {names}"}
                return {"ok": False, "error": "Usage: /plugin marketplace <add <source> | list | remove <name> | update [name]>"}

            if sub == "install":
                if not rest:
                    return {"ok": False, "error": "Usage: /plugin install <plugin@marketplace | owner/repo | url | path>"}
                rec = ext.install_plugin(rest)
                runtime._skill_reg_cache = None
                slash_list = [f"`/{rec.name}:{s}`" for s in rec.skills[:12]]
                more = f" (+{len(rec.skills) - 12} more)" if len(rec.skills) > 12 else ""
                skills_note = f"\nSlash commands: {', '.join(slash_list)}{more}" if slash_list else ""
                return {
                    "ok": True,
                    "command": cmd,
                    "plugin": rec.to_dict(),
                    "output": f"Installed `{rec.name}`. Plugin is now active ({len(rec.skills)} skill(s), {len(rec.mcp_servers)} MCP(s)).{skills_note}",
                }

            if sub in ("remove", "uninstall", "rm"):
                if not rest:
                    return {"ok": False, "error": "Usage: /plugin remove <name>"}
                ext.remove_plugin(rest)
                runtime._skill_reg_cache = None
                return {"ok": True, "command": cmd, "output": f"Removed plugin: `{rest}`"}

            if sub in ("enable", "disable"):
                if not rest:
                    return {"ok": False, "error": f"Usage: /plugin {sub} <name>"}
                rec = ext.toggle_plugin(rest, sub == "enable")
                runtime._skill_reg_cache = None
                return {"ok": True, "command": cmd, "plugin": rec.to_dict(), "output": f"Plugin `{rec.name}` {'enabled' if rec.enabled else 'disabled'}."}

            return {
                "ok": False,
                "error": "Usage: /plugin <marketplace add <source> | install <spec> | list | enable <name> | disable <name> | remove <name>>",
            }
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    if cmd == "/agents":
        from ..swarm.delegation import BUILTIN_AGENT_PRESETS

        lines = [f"- `{k}`: {v}" for k, v in BUILTIN_AGENT_PRESETS.items()]
        return {"ok": True, "command": cmd, "output": "Built-in agent presets:\n" + "\n".join(lines)}

    if cmd == "/btw":
        from ..context.side_question import run_side_question

        if not arg:
            return {"ok": False, "error": "Usage: /btw <side question>"}
        if agent is None:
            return {"ok": False, "error": "No active agent available."}
        model_spec = runtime.get_active_model_override(session_id)
        prov = runtime._resolve_provider(model_spec) if model_spec else agent.model
        history = mem_mgr.recent_session_messages(session_id=session_id, limit=40) if mem_mgr is not None else []
        sq = await run_side_question(prov, history, arg)
        return {"ok": True, "command": cmd, "ephemeral": True, "output": sq.response}

    if cmd == "/loop":
        from ..services.loop import execute_loop_command

        return await execute_loop_command(arg, runtime=runtime, session_id=session_id, agent=agent)

    if cmd == "/oauth":
        from ..providers.oauth import OAuthProviderManager

        mgr = getattr(runtime, "_oauth_mgr", None)
        if mgr is None:
            mgr = OAuthProviderManager(storage)
            runtime._oauth_mgr = mgr
        parts_o = arg.split()
        sub_o = parts_o[0].lower() if parts_o else "status"
        if sub_o == "status":
            lines = [
                f"- `{p['id']}` ({p['name']}): **{p['status']}**"
                + (f" — {p['account_label']}" if p.get("account_label") else "")
                + (f" (code `{p['user_code']}` at {p['verification_url']})" if p.get("user_code") else "")
                for p in mgr.list_providers()
            ]
            return {"ok": True, "command": cmd, "output": "OAuth providers:\n" + "\n".join(lines)}
        if sub_o == "connect" and len(parts_o) >= 2:
            pid = parts_o[1].lower()
            mode = parts_o[2].lower() if len(parts_o) >= 3 else None
            try:
                st = await mgr.start_login(pid, mode=mode)
            except KeyError as exc:
                return {"ok": False, "error": str(exc)}
            if st.get("user_code"):
                return {
                    "ok": True,
                    "command": cmd,
                    "output": f"Visit `{st['verification_url']}` and enter code **`{st['user_code']}`** to connect `{st['name']}`.",
                }
            if st.get("auth_url"):
                return {
                    "ok": True,
                    "command": cmd,
                    "output": f"Open `{st['auth_url']}` in your browser to connect `{st['name']}`.",
                }
            return {"ok": False, "error": str(st.get("error") or "OAuth sign-in failed")}
        if sub_o == "refresh" and len(parts_o) >= 2:
            pid = parts_o[1].lower()
            try:
                st = await mgr.refresh(pid)
            except (KeyError, ValueError) as exc:
                return {"ok": False, "error": str(exc)}
            if st.get("error"):
                return {"ok": False, "error": str(st["error"])}
            return {"ok": True, "command": cmd, "output": f"Refreshed `{pid}` ({st.get('account_label') or st.get('status')})."}
        if sub_o == "disconnect" and len(parts_o) >= 2:
            pid = parts_o[1].lower()
            try:
                await mgr.disconnect(pid)
            except KeyError as exc:
                return {"ok": False, "error": str(exc)}
            return {"ok": True, "command": cmd, "output": f"Disconnected OAuth provider `{pid}`."}
        return {"ok": False, "error": "Usage: /oauth [status | connect <github_copilot|openai_chatgpt> [browser|device] | refresh <id> | disconnect <id>]"}

    if cmd == "/stats":
        events = runtime.event_bus.replay_since(0, session_id=session_id)
        in_tok = out_tok = cached_tok = steps = tool_calls = 0
        for ev in events:
            if ev.type == "step.end":
                steps += 1
                u = ev.data.get("usage") or {}
                in_tok += int(u.get("input_tokens") or 0)
                out_tok += int(u.get("output_tokens") or 0)
                cached_tok += int(u.get("cached_tokens") or 0)
            elif ev.type == "tool.call":
                tool_calls += 1
        cache_pct = (cached_tok / in_tok * 100.0) if in_tok > 0 else 0.0
        msg_count = len(mem_mgr.recent_session_messages(session_id=session_id, limit=500)) if mem_mgr is not None else 0
        out = (
            f"### Session Stats (`{session_id}`)\n"
            f"- Messages: `{msg_count}` | Steps: `{steps}` | Tool calls: `{tool_calls}`\n"
            f"- Tokens: `in={in_tok:,}` | `cached={cached_tok:,}` (`{cache_pct:.1f}%`) | `out={out_tok:,}`"
        )
        return {"ok": True, "command": cmd, "output": out}

    if cmd == "/files":
        events = runtime.event_bus.replay_since(0, session_id=session_id)
        touched: dict[str, set[str]] = {}
        for ev in events:
            if ev.type == "tool.call":
                name = str(ev.data.get("name") or "")
                args = ev.data.get("args") or {}
                if isinstance(args, dict):
                    p = args.get("path") or args.get("file_path") or args.get("notebook_path")
                    if p:
                        touched.setdefault(str(p), set()).add(name)
        if not touched:
            return {"ok": True, "command": cmd, "output": "(no files touched in this session yet)"}
        lines = [f"- `{p}` ({', '.join(sorted(ops))})" for p, ops in sorted(touched.items())]
        return {"ok": True, "command": cmd, "output": f"Files touched ({len(touched)}):\n" + "\n".join(lines[:60])}

    if cmd == "/tag":
        tags_map = getattr(runtime, "_session_tags", None)
        if tags_map is None:
            tags_map = {}
            runtime._session_tags = tags_map
        if not arg:
            cur_tag = tags_map.get(session_id, "")
            return {"ok": True, "command": cmd, "output": f"Current session tag: `{cur_tag or '(none)'}`"}
        clean_tag = arg.strip()[:48]
        tags_map[session_id] = clean_tag
        if mem_mgr is not None:
            cur_sum = ""
            for s in runtime.list_sessions(limit=100):
                if s.get("session_id") == session_id:
                    cur_sum = str(s.get("summary") or "")
                    break
            prefix = f"[tag:{clean_tag}] "
            if not cur_sum.startswith(prefix):
                mem_mgr.set_session_summary(session_id=session_id, summary=(prefix + cur_sum).strip()[:160])
        return {"ok": True, "command": cmd, "tag": clean_tag, "output": f"Tagged session `{session_id}` as `{clean_tag}`"}

    if cmd == "/copy":
        msgs = mem_mgr.recent_session_messages(session_id=session_id, limit=50) if mem_mgr is not None else []
        last_asst = next((m.content for m in reversed(msgs) if m.role == Role.ASSISTANT and (m.content or "").strip()), "")
        if not last_asst:
            return {"ok": False, "error": "No assistant response to copy yet."}
        return {"ok": True, "command": cmd, "copy_text": last_asst, "output": f"Ready to copy ({len(last_asst):,} chars)."}

    if cmd == "/resume":
        from ..services.session_search import search_sessions

        rows = runtime.list_sessions(limit=100)
        tags_map = getattr(runtime, "_session_tags", {})
        for r in rows:
            if r.get("session_id") in tags_map:
                r["tag"] = tags_map[r["session_id"]]
        ranked = await search_sessions(arg, rows, limit=10)
        if not ranked:
            return {"ok": True, "command": cmd, "output": "No matching sessions found."}
        lines = [f"- `{r['session_id']}` — {str(r.get('summary') or '(untitled)')[:80]}" for r in ranked]
        return {"ok": True, "command": cmd, "sessions": ranked, "output": "Matching sessions:\n" + "\n".join(lines)}

    if cmd == "/coordinator":
        from ..swarm.coordinator import is_coordinator_mode, set_coordinator_mode

        if not arg:
            return {"ok": True, "command": cmd, "output": f"Coordinator Mode: `{'on' if is_coordinator_mode() else 'off'}`"}
        val = arg.lower() in ("on", "true", "1", "enable")
        set_coordinator_mode(val)
        return {"ok": True, "command": cmd, "coordinator": val, "output": f"Coordinator Mode -> `{'on' if val else 'off'}`"}

    if cmd == "/cache":
        tracker = getattr(runtime, "cache_tracker", None)
        if tracker is None:
            return {"ok": True, "command": cmd, "output": "Prompt cache tracker has no samples yet."}
        return {"ok": True, "command": cmd, "output": tracker.format_status(session_id)}

    if cmd == "/magic-docs":
        reg = getattr(runtime, "magic_docs", None)
        if reg is None:
            return {"ok": True, "command": cmd, "output": "No `# MAGIC DOC:` files tracked in this session."}
        if arg.lower() == "update" and agent is not None and mem_mgr is not None:
            model_spec = runtime.get_active_model_override(session_id)
            prov = runtime._resolve_provider(model_spec) if model_spec else agent.model
            msgs = mem_mgr.recent_session_messages(session_id=session_id, limit=20)
            updated = await reg.update_all(prov, msgs)
            return {"ok": True, "command": cmd, "output": f"Updated {len(updated)} Magic Doc(s): {updated or '(no changes)'}"}
        tracked = reg.list_tracked()
        if not tracked:
            return {"ok": True, "command": cmd, "output": "No `# MAGIC DOC:` files tracked yet."}
        lines = [f"- `{t['path']}` — {t['title']}" for t in tracked]
        return {"ok": True, "command": cmd, "output": "Tracked Magic Docs:\n" + "\n".join(lines)}

    # Prompt-expanding workflow commands (/init, /review, /security-review, /commit)
    workflows = {
        "/init": "Inspect this repository structure, test runner, and conventions, then write a concise `AGENTS.md` at the workspace root.",
        "/review": (
            "You are an expert code reviewer. Inspect `git status` and `git diff` (or `gh pr diff <number>` if a PR number is given), "
            "read affected files, and provide a thorough severity-ordered code review covering correctness, conventions, performance, "
            "test coverage, and security with exact `file:line` references."
        ),
        "/security-review": (
            "You are a senior security engineer conducting a high-confidence (>80% exploitability) security review of the pending changes. "
            "Run `git status` and `git diff`, examine input validation (SQLi, command injection, path traversal, XSS, SSRF), "
            "auth/authz, crypto/secrets, and unsafe deserialization. Exclude theoretical DoS, test-only files, and docs. "
            "Report only HIGH and MEDIUM findings with exact `file:line`, severity, category, exploit scenario, and concrete fix."
        ),
        "/commit": "Inspect `git status` and `git diff`, stage the intended changes, and create a clean, accurate git commit.",
    }
    if cmd in workflows:
        return {"ok": True, "command": cmd, "run_prompt": workflows[cmd] + (f"\nFocus: {arg}" if arg else "")}

    # Connector slash commands (e.g. /instagram, /devto, /linear)
    from .connectors import ConnectorStore

    cstore = ConnectorStore(storage_dir=storage)
    slug = cmd.lstrip("/").lower()
    for c in cstore.list_connectors():
        if str(c.get("id") or "").strip().lower() == slug:
            tools_desc: list[str] = []
            for t in (c.get("read_only_tools") or []) + (c.get("write_delete_tools") or []):
                if isinstance(t, dict) and t.get("name"):
                    tools_desc.append(f"- `{t['name']}`: {t.get('desc') or t.get('label') or ''}")
            tool_block = ("\nAvailable tools (use `tool_search` if deferred):\n" + "\n".join(tools_desc)) if tools_desc else ""
            req = arg or f"Check status or help me use the {c.get('name', slug)} connector."
            return {
                "ok": True,
                "command": cmd,
                "run_prompt": (
                    f"<connector-command name=\"{c.get('name', slug)}\" id=\"{slug}\">\n"
                    f"Use the `{slug}` MCP connector tools for this request.{tool_block}\n"
                    f"</connector-command>\n{req}"
                ),
            }

    return {"ok": False, "error": f"Unknown command: {cmd}"}
