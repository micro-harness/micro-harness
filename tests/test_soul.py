# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: tests/test_soul.py - Tests/benchmark module (tests/test_soul.py).

from __future__ import annotations

import asyncio
import pathlib

from harness import Agent, DEFAULT_SYSTEM_PROMPT, Runtime
from harness.core.soul import compose_system_prompt, load_soul, parse_simple_yaml, render_soul_block
from harness.providers.mock import MockProvider
from harness.swarm import SubagentDelegator


def test_parse_simple_yaml_handles_nested_personality_config() -> None:
    sample = """
personality:
  confidence: high
  humour: dry
  communication:
    natural: true
    robotic_phrases: false
  roles:
    security:
      style: skeptical and vigilant
      sarcasm: none
"""
    parsed = parse_simple_yaml(sample)
    p = parsed["personality"]
    assert p["confidence"] == "high"
    assert p["communication"]["natural"] is True
    assert p["communication"]["robotic_phrases"] is False
    assert p["roles"]["security"]["style"] == "skeptical and vigilant"


def test_load_soul_from_repo_and_role_overlays() -> None:
    repo_root = pathlib.Path(__file__).resolve().parents[1]
    profile = load_soul(search_dirs=(repo_root,))
    assert profile is not None
    assert "The Identity Behind the Intelligence" in profile.soul_text
    assert profile.personality["confidence"] == "high"
    assert profile.personality["sarcasm"] == "moderate"
    assert profile.communication["concise"] is True

    sec_block = render_soul_block(profile, role="security")
    assert "skeptical and vigilant" in sec_block
    assert "sarcasm: none" in sec_block

    code_block = render_soul_block(profile, role="code-inspector")
    assert "blunt and precise" in code_block

    combined = compose_system_prompt(DEFAULT_SYSTEM_PROMPT, profile, role="research")
    assert "Tool Usage Policy" in combined
    assert "curious and analytical" in combined


def test_subagent_inherits_soul_with_role_overlay() -> None:
    captured_system: list[str] = []

    class CapturingChild(MockProvider):
        async def stream(self, messages, *, tools=None, temperature=None, max_tokens=None):
            for m in messages:
                if m.role.value == "system":
                    captured_system.append(m.content)
            async for ch in super().stream(messages, tools=tools):
                yield ch

    async def _run() -> None:
        repo_root = pathlib.Path(__file__).resolve().parents[1]
        profile = load_soul(search_dirs=(repo_root,))
        rt = Runtime()
        delegator = SubagentDelegator(rt, default_model=CapturingChild(), soul_profile=profile)
        h = await delegator.spawn("Audit auth boundary", role="security", label="sec-audit")
        await delegator.wait(h.task_id)
        rt.close()

    asyncio.run(_run())
    assert captured_system
    assert "The Identity Behind the Intelligence" in captured_system[0]
    assert "skeptical and vigilant" in captured_system[0]
