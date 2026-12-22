# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: tests/test_extensions.py - Tests/benchmark module (tests/test_extensions.py).

from __future__ import annotations

import json
import pathlib

from harness.core.extensions import ExtensionManager, detect_plugin_manifest, parse_github_url


def test_parse_github_url_variants() -> None:
    url, repo, branch, subdir = parse_github_url("https://github.com/acme/demo-plugin/tree/main/plugins/foo")
    assert url == "https://github.com/acme/demo-plugin.git"
    assert repo == "demo-plugin"
    assert branch == "main"
    assert subdir == "plugins/foo"

    url2, repo2, branch2, subdir2 = parse_github_url("acme/bar")
    assert url2 == "https://github.com/acme/bar.git"
    assert repo2 == "bar"
    assert branch2 == "" and subdir2 == ""


def test_install_claude_codex_and_antigravity_local_plugins(tmp_path: pathlib.Path) -> None:
    # Claude Code layout
    cc = tmp_path / "cc_plug"
    (cc / ".claude-plugin").mkdir(parents=True)
    (cc / ".claude-plugin" / "plugin.json").write_text(
        json.dumps({"name": "cc-helper", "version": "1.0.0", "description": "Claude Code plugin"}),
        encoding="utf-8",
    )
    (cc / "skills" / "audit").mkdir(parents=True)
    (cc / "skills" / "audit" / "SKILL.md").write_text("# Audit", encoding="utf-8")
    (cc / ".mcp.json").write_text(
        json.dumps({"mcpServers": {"cc-mcp": {"command": "npx", "args": ["-y", "demo-mcp"]}}}),
        encoding="utf-8",
    )

    # Codex layout
    cx = tmp_path / "cx_plug"
    (cx / ".codex-plugin").mkdir(parents=True)
    (cx / ".codex-plugin" / "plugin.json").write_text(json.dumps({"name": "cx-helper"}), encoding="utf-8")

    # Antigravity layout
    ag = tmp_path / "ag_plug"
    ag.mkdir()
    (ag / "plugin.json").write_text(json.dumps({"name": "ag-helper"}), encoding="utf-8")

    store = tmp_path / "store"
    mgr = ExtensionManager(store)

    r1 = mgr.install_plugin(str(cc))
    assert r1.format == "claude-code"
    assert r1.skills == ["audit"]
    assert r1.mcp_servers == ["cc-mcp"]
    assert mgr.mcps["cc-mcp"].enabled is True

    r2 = mgr.install_plugin(str(cx))
    assert r2.format == "codex"

    r3 = mgr.install_plugin(str(ag))
    assert r3.format == "antigravity"

    # Toggle plugin off disables its owned MCP too
    mgr.toggle_plugin("cc-helper", False)
    assert mgr.plugins["cc-helper"].enabled is False
    assert mgr.mcps["cc-mcp"].enabled is False

    # Install standalone remote MCP and toggle it
    m = mgr.install_mcp("docs-mcp", url="https://example.com/mcp/sse")
    assert m.transport == "sse"
    mgr.toggle_mcp("docs-mcp", False)

    # Persistence across reload
    mgr2 = ExtensionManager(store)
    assert mgr2.plugins["cc-helper"].enabled is False
    assert mgr2.plugins["cx-helper"].format == "codex"
    assert mgr2.plugins["ag-helper"].format == "antigravity"
    assert mgr2.mcps["docs-mcp"].enabled is False
    assert len(mgr2.tools()) == 6
