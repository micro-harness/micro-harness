# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/extensibility/extensions.py - Zero-dependency plugin & MCP installer/manager for `micro-harness`.

"""Zero-dependency plugin & MCP installer/manager for `micro-harness`.

Supports installing plugins from GitHub URLs (or local paths) across formats:
- Standard dot-plugin (`.claude-plugin/plugin.json`)
- Codex (`.codex-plugin/plugin.json`)
- Antigravity (`plugin.json`, `skills/`, `.mcp.json`)
- Generic MCP / skill repositories (`mcp.json`, `.mcp.json`, `SKILL.md`)

Persists installed plugins and MCP servers with per-item `enabled` toggles in
`<storage>/extensions.json`. Zero external runtime dependencies.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import json
import os
import pathlib
import re
import shutil
import stat
import subprocess
from typing import Any, Callable
import urllib.parse
import urllib.request

from ..tools.base import ToolSpec, tool as make_tool


@dataclass(slots=True)
class PluginRecord:
    name: str
    source: str
    path: str
    format: str = "generic"  # plugin-manifest | codex | antigravity | generic
    enabled: bool = True
    version: str = ""
    description: str = ""
    skills: list[str] = field(default_factory=list)
    mcp_servers: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class McpServerRecord:
    name: str
    source: str = ""
    transport: str = "stdio"  # stdio | http | sse
    command: str = ""
    args: list[str] = field(default_factory=list)
    url: str = ""
    env: dict[str, str] = field(default_factory=dict)
    plugin: str = ""
    enabled: bool = True

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


_GITHUB_RE = re.compile(
    r"^(?:https?://github\.com/|git@github\.com:)?([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?(?:/tree/([^/]+)(?:/(.*))?)?/?$"
)


def parse_github_url(raw: str) -> tuple[str, str, str, str]:
    """Return (clone_url, repo_name, branch, subdir) from a GitHub URL or `owner/repo`."""
    s = raw.strip()
    m = _GITHUB_RE.match(s)
    if not m:
        raise ValueError(f"Unsupported GitHub URL: {raw!r}")
    owner, repo, branch, subdir = m.group(1), m.group(2), m.group(3) or "", (m.group(4) or "").strip("/")
    return f"https://github.com/{owner}/{repo}.git", repo, branch, subdir


def detect_plugin_manifest(root: pathlib.Path) -> dict[str, Any]:
    """Auto-detect standard plugin manifest (`.claude-plugin`, `.codex-plugin`, `plugin.json`) or generic layout."""
    candidates = [
        ("plugin-manifest", root / ".claude-plugin" / "plugin.json"),
        ("codex", root / ".codex-plugin" / "plugin.json"),
        ("antigravity", root / "plugin.json"),
    ]
    fmt = "generic"
    manifest: dict[str, Any] = {}
    for kind, path in candidates:
        if path.is_file():
            fmt = kind
            try:
                manifest = json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                manifest = {}
            break

    from .skills import SkillRegistry

    reg = SkillRegistry([root])
    skills = [s.name for s in reg.list()][:500]
    if fmt == "generic" and skills:
        fmt = "skills-pack"

    mcp_configs: dict[str, dict[str, Any]] = {}
    for mcp_path in (root / ".mcp.json", root / "mcp.json", root / ".claude-plugin" / "mcp.json"):
        if mcp_path.is_file():
            try:
                raw = json.loads(mcp_path.read_text(encoding="utf-8"))
                servers = raw.get("mcpServers", raw) if isinstance(raw, dict) else {}
                if isinstance(servers, dict):
                    for name, cfg in servers.items():
                        if isinstance(cfg, dict):
                            mcp_configs[str(name)] = cfg
            except Exception:
                pass

    inline_mcp = manifest.get("mcpServers") if isinstance(manifest, dict) else None
    if isinstance(inline_mcp, dict):
        for name, cfg in inline_mcp.items():
            if isinstance(cfg, dict):
                mcp_configs.setdefault(str(name), cfg)

    return {
        "format": fmt,
        "name": str(manifest.get("name") or root.name),
        "version": str(manifest.get("version") or ""),
        "description": str(manifest.get("description") or ""),
        "skills": skills,
        "mcp_configs": mcp_configs,
    }


def search_skills_sh(query: str, limit: int = 8, timeout: float = 8.0) -> list[dict[str, Any]]:
    """Query the public `skills.sh` registry (`vercel-labs/skills` ecosystem) for matching skills."""
    q = (query or "").strip()
    if not q:
        return []
    url = f"https://skills.sh/api/search?q={urllib.parse.quote(q)}&limit={max(1, min(int(limit), 20))}"
    req = urllib.request.Request(url, headers={"User-Agent": "micro-harness", "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8", errors="replace"))
    raw_skills = data.get("skills") if isinstance(data, dict) else []
    if not isinstance(raw_skills, list):
        return []
    out: list[dict[str, Any]] = []
    for item in raw_skills:
        if not isinstance(item, dict):
            continue
        out.append(
            {
                "id": str(item.get("id") or ""),
                "source": str(item.get("source") or ""),
                "skill_id": str(item.get("skillId") or item.get("name") or ""),
                "name": str(item.get("name") or ""),
                "installs": int(item.get("installs") or 0),
            }
        )
    return out


class ExtensionManager:
    """Manages installed plugins and MCP servers with persistent enable/disable toggles."""

    def __init__(self, storage_dir: str | pathlib.Path | None = None) -> None:
        self._base = pathlib.Path(storage_dir) if storage_dir else None
        self._plugins_dir = (self._base / "plugins") if self._base else None
        self._state_file = (self._base / "extensions.json") if self._base else None
        self.plugins: dict[str, PluginRecord] = {}
        self.mcps: dict[str, McpServerRecord] = {}
        self._load()

    def _load(self) -> None:
        if self._state_file is None or not self._state_file.is_file():
            return
        try:
            raw = json.loads(self._state_file.read_text(encoding="utf-8"))
        except Exception:
            return
        dirty = False
        for item in raw.get("plugins", []):
            if isinstance(item, dict) and item.get("name"):
                rec = PluginRecord(**{k: v for k, v in item.items() if k in PluginRecord.__slots__})
                if not rec.skills and rec.path and pathlib.Path(rec.path).is_dir():
                    info = detect_plugin_manifest(pathlib.Path(rec.path))
                    if info["skills"]:
                        rec.skills = info["skills"]
                        if rec.format == "generic":
                            rec.format = info["format"]
                        dirty = True
                self.plugins[rec.name] = rec
        for item in raw.get("mcps", []):
            if isinstance(item, dict) and item.get("name"):
                rec = McpServerRecord(**{k: v for k, v in item.items() if k in McpServerRecord.__slots__})
                self.mcps[rec.name] = rec
        if dirty:
            self._save()

    def _save(self) -> None:
        if self._state_file is None:
            return
        self._state_file.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "plugins": [p.to_dict() for p in self.plugins.values()],
            "mcps": [m.to_dict() for m in self.mcps.values()],
        }
        self._state_file.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    def snapshot(self) -> dict[str, Any]:
        return {
            "plugins": [p.to_dict() for p in self.plugins.values()],
            "mcps": [m.to_dict() for m in self.mcps.values()],
        }

    def install_plugin(self, source: str, *, name: str = "") -> PluginRecord:
        """Install a plugin from a GitHub URL or existing local directory."""
        src = source.strip()
        local_src = pathlib.Path(src)
        subdir = ""
        if local_src.is_dir():
            repo_name = local_src.name
            target = local_src.resolve()
        else:
            clone_url, repo_name, branch, subdir = parse_github_url(src)
            if self._plugins_dir is None:
                raise RuntimeError("Persistent storage directory required to clone GitHub plugins.")
            self._plugins_dir.mkdir(parents=True, exist_ok=True)
            dest_name = name.strip() or repo_name
            dest = self._plugins_dir / re.sub(r"[^A-Za-z0-9_.-]+", "-", dest_name)
            if dest.exists():
                def _handle_ro(func: Any, path: str, _exc: Any) -> None:
                    try:
                        os.chmod(path, stat.S_IWRITE)
                        func(path)
                    except Exception:
                        pass
                shutil.rmtree(dest, onerror=_handle_ro)
            from ..core.subproc import win_no_window_kwargs

            cmd = ["git", "clone", "--depth", "1"]
            if branch:
                cmd.extend(["--branch", branch])
            cmd.extend([clone_url, str(dest)])
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60, **win_no_window_kwargs())
            if proc.returncode != 0:
                raise RuntimeError(f"git clone failed: {proc.stderr.strip() or proc.stdout.strip()}")
            target = (dest / subdir).resolve() if subdir else dest.resolve()
            if not target.is_relative_to(dest.resolve()):
                shutil.rmtree(dest, ignore_errors=True)
                raise ValueError(f"Plugin subdirectory escapes repository root: {subdir!r}")

        info = detect_plugin_manifest(target)
        plugin_name = name.strip() or info["name"] or repo_name
        added_mcps: list[str] = []
        for mname, cfg in info["mcp_configs"].items():
            url = str(cfg.get("url") or "")
            command = str(cfg.get("command") or "")
            args = [str(a) for a in cfg.get("args", [])] if isinstance(cfg.get("args"), list) else []
            env = {str(k): str(v) for k, v in cfg.get("env", {}).items()} if isinstance(cfg.get("env"), dict) else {}
            transport = "sse" if url.endswith("/sse") else ("http" if url else "stdio")
            self.mcps[mname] = McpServerRecord(
                name=mname,
                source=src,
                transport=transport,
                command=command,
                args=args,
                url=url,
                env=env,
                plugin=plugin_name,
                enabled=True,
            )
            added_mcps.append(mname)

        rec = PluginRecord(
            name=plugin_name,
            source=src,
            path=str(target),
            format=info["format"],
            enabled=True,
            version=info["version"],
            description=info["description"],
            skills=info["skills"],
            mcp_servers=added_mcps,
        )
        self.plugins[plugin_name] = rec
        self._save()
        return rec

    def toggle_plugin(self, name: str, enabled: bool) -> PluginRecord:
        rec = self.plugins.get(name)
        if rec is None:
            raise KeyError(f"Unknown plugin: {name}")
        rec.enabled = bool(enabled)
        # Keep plugin-owned MCPs synchronized when toggling the parent plugin
        for mname in rec.mcp_servers:
            if mname in self.mcps and self.mcps[mname].plugin == rec.name:
                self.mcps[mname].enabled = rec.enabled
        self._save()
        return rec

    def install_mcp(
        self,
        name: str,
        *,
        source: str = "",
        command: str = "",
        args: list[str] | None = None,
        url: str = "",
        env: dict[str, str] | None = None,
    ) -> McpServerRecord:
        """Install/configure an MCP server from a GitHub URL, stdio command, or remote URL."""
        mname = name.strip()
        if not mname:
            raise ValueError("MCP server name is required.")

        cmd = command.strip()
        arg_list = list(args or [])
        remote_url = url.strip()
        src = source.strip()

        if src and not cmd and not remote_url:
            if src.startswith("http://") or src.startswith("https://"):
                if "github.com/" in src:
                    # Clone/inspect repo for .mcp.json or fall back to npx/python hint
                    rec_plugin = self.install_plugin(src, name=mname)
                    if rec_plugin.mcp_servers:
                        return self.mcps[rec_plugin.mcp_servers[0]]
                    cmd = "npx"
                    arg_list = ["-y", src]
                else:
                    remote_url = src
            else:
                parts = src.split()
                cmd = parts[0]
                arg_list = parts[1:]

        transport = "sse" if remote_url.endswith("/sse") else ("http" if remote_url else "stdio")
        rec = McpServerRecord(
            name=mname,
            source=src or remote_url or cmd,
            transport=transport,
            command=cmd,
            args=arg_list,
            url=remote_url,
            env=dict(env or {}),
            enabled=True,
        )
        self.mcps[mname] = rec
        self._save()
        return rec

    def toggle_mcp(self, name: str, enabled: bool) -> McpServerRecord:
        rec = self.mcps.get(name)
        if rec is None:
            raise KeyError(f"Unknown MCP server: {name}")
        rec.enabled = bool(enabled)
        self._save()
        return rec

    def tools(
        self,
        *,
        on_install: Callable[[PluginRecord], None] | None = None,
    ) -> tuple[ToolSpec, ...]:
        """Expose unified plugin_manage and mcp_manage tools (saves 4 schemas per turn)."""
        mgr = self

        @make_tool
        def plugin_manage(
            action: str = "list",
            name: str = "",
            github_url: str = "",
            query: str = "",
            enabled: bool = True,
        ) -> str:
            """Manage plugins & skills: action=list|search|install|toggle."""
            act = (action or "list").strip().lower()
            try:
                if act == "list":
                    return json.dumps([p.to_dict() for p in mgr.plugins.values()])
                if act == "search":
                    return json.dumps(search_skills_sh(query or name))
                if act == "install":
                    rec = mgr.install_plugin(github_url, name=name)
                    if on_install is not None:
                        on_install(rec)
                    return json.dumps(rec.to_dict())
                if act == "toggle":
                    return json.dumps(mgr.toggle_plugin(name, enabled).to_dict())
                return "ERROR: action must be list|search|install|toggle"
            except Exception as exc:
                return f"ERROR: {exc}"

        @make_tool
        def mcp_manage(
            action: str = "list",
            name: str = "",
            source: str = "",
            command: str = "",
            args: str = "",
            url: str = "",
            enabled: bool = True,
        ) -> str:
            """Manage MCP servers: action=list|install|toggle."""
            act = (action or "list").strip().lower()
            try:
                if act == "list":
                    return json.dumps([m.to_dict() for m in mgr.mcps.values()])
                if act == "install":
                    arg_list = [a for a in args.split() if a] if args.strip() else []
                    return json.dumps(mgr.install_mcp(name, source=source, command=command, args=arg_list, url=url).to_dict())
                if act == "toggle":
                    return json.dumps(mgr.toggle_mcp(name, enabled).to_dict())
                return "ERROR: action must be list|install|toggle"
            except Exception as exc:
                return f"ERROR: {exc}"

        return (plugin_manage, mcp_manage)
