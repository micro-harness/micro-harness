# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: tests/test_plugin_marketplace.py - Tests for plugin marketplaces, @marketplace install, and /plugin:skill slash expansion.

from __future__ import annotations

import json
import pathlib

import pytest

from harness.core.agent import Agent
from harness.core.runtime import Runtime
from harness.extensibility.commands import execute_slash_command
from harness.extensibility.extensions import ExtensionManager
from harness.extensibility.skills import SkillRegistry
from harness.providers.mock import MockProvider


def _make_fake_marketplace(root: pathlib.Path) -> pathlib.Path:
    mp_dir = root / "claude-animation-skills"
    (mp_dir / ".claude-plugin").mkdir(parents=True)
    (mp_dir / ".claude-plugin" / "marketplace.json").write_text(
        json.dumps(
            {
                "name": "claude-animation-skills",
                "description": "Animation skills marketplace",
                "plugins": [
                    {"name": "animation-skills", "source": "./", "description": "16 animation skills"}
                ],
            }
        ),
        encoding="utf-8",
    )
    (mp_dir / ".claude-plugin" / "plugin.json").write_text(
        json.dumps({"name": "animation-skills", "version": "1.2.0", "description": "Animation skills"}),
        encoding="utf-8",
    )
    skill_dir = mp_dir / "skills" / "roblox"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        "---\nname: roblox\ndescription: Roblox-style blocky world animation\n---\n\n# /roblox\n\nBuild blocky scenes.\n",
        encoding="utf-8",
    )
    return mp_dir


def test_marketplace_add_and_plugin_install(tmp_path: pathlib.Path) -> None:
    mp_src = _make_fake_marketplace(tmp_path / "src")
    storage = tmp_path / "storage"
    mgr = ExtensionManager(storage)

    mrec = mgr.add_marketplace(str(mp_src))
    assert mrec.name == "claude-animation-skills"
    assert len(mrec.plugins) == 1

    prec = mgr.install_plugin("animation-skills@claude-animation-skills")
    assert prec.name == "animation-skills"
    assert prec.marketplace == "claude-animation-skills"
    assert "roblox" in prec.skills

    # Reload from disk and verify persistence
    mgr2 = ExtensionManager(storage)
    assert "claude-animation-skills" in mgr2.marketplaces
    assert "animation-skills" in mgr2.plugins
    assert mgr2.plugins["animation-skills"].marketplace == "claude-animation-skills"

    mgr2.remove_plugin("animation-skills")
    assert "animation-skills" not in mgr2.plugins


def test_skill_registry_plugin_namespacing(tmp_path: pathlib.Path) -> None:
    mp_src = _make_fake_marketplace(tmp_path)
    reg = SkillRegistry()
    reg.scan(mp_src, plugin="animation-skills")

    by_ns = reg.get("animation-skills:roblox")
    by_short = reg.get("/roblox")
    assert by_ns is not None
    assert by_short is not None
    assert by_ns.slash_name == "animation-skills:roblox"

    body = reg.load_body("animation-skills:roblox")
    assert "Base directory for this skill:" in body["text"]
    assert "Build blocky scenes." in body["text"]


@pytest.mark.asyncio
async def test_slash_command_plugin_marketplace_and_skill_expansion(tmp_path: pathlib.Path) -> None:
    mp_src = _make_fake_marketplace(tmp_path / "src")
    storage = tmp_path / "storage"

    class _FakeModel(MockProvider):
        def __init__(self) -> None:
            super().__init__()
            self.seen_messages: list[str] = []

        async def stream(self, messages, *, tools=None, temperature=None, max_tokens=None):  # type: ignore[override]
            for m in messages:
                self.seen_messages.append(str(m.content or ""))
            async for ch in super().stream(messages, tools=tools):
                yield ch

    model = _FakeModel()
    rt = Runtime(
        storage=storage,
        workspace_root=tmp_path,
        enable_coding_tools=False,
        enable_web_tools=False,
        enable_delegation=False,
    )
    agent = Agent(id="test", model=model, instructions="You are helpful.")

    res_add = await execute_slash_command(f"/plugin marketplace add {mp_src}", runtime=rt, session_id="s1", agent=agent)
    assert res_add["ok"] is True
    assert "claude-animation-skills" in res_add["output"]

    res_inst = await execute_slash_command(
        "/plugin install animation-skills@claude-animation-skills",
        runtime=rt,
        session_id="s1",
        agent=agent,
    )
    assert res_inst["ok"] is True
    assert "/animation-skills:roblox" in res_inst["output"]

    # Now invoke `/animation-skills:roblox TITLE: Test` via runtime.run
    run_res = await rt.run(agent, "/animation-skills:roblox TITLE: The Town Where Lies Become Bricks", session_id="s1")
    assert run_res.output is not None
    joined = "\n".join(model.seen_messages)
    assert "Base directory for this skill:" in joined
    assert "Build blocky scenes." in joined
    assert "<command-args>\nTITLE: The Town Where Lies Become Bricks\n</command-args>" in joined
