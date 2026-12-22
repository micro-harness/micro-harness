# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: tests/test_adaptation.py - Tests/benchmark module (tests/test_adaptation.py).

from __future__ import annotations

import asyncio
import pathlib

from harness import Agent, Runtime
from harness.core.adaptation import UserAdaptationEngine
from harness.providers.mock import MockProvider


def test_user_adaptation_learns_after_two_turns_and_persists(tmp_path: pathlib.Path) -> None:
    store = tmp_path / "user_profile.json"
    eng = UserAdaptationEngine(store, min_turns=2)

    eng.observe("yo quick fix for my python sqlite bug pls, keep it short")
    # Not yet injected after 1 turn
    assert eng.build_adaptation_block() == ""

    eng.observe("nah not that, I meant batch commits in python sqlite. don't explain basics")
    block = eng.build_adaptation_block()
    assert "<user_adaptation" in block
    assert "casual tone" in block
    assert "python" in block and "sqlite" in block
    assert "keep it short" in block.lower()
    assert "Recent corrections" in block

    # Persists cleanly across reload
    eng2 = UserAdaptationEngine(store, min_turns=2)
    assert eng2.profile.turns == 2
    assert eng2.profile.formality == "casual"


def test_runtime_injects_user_adaptation_on_pre_step(tmp_path: pathlib.Path) -> None:
    seen_prompt: list[str] = []

    class Capture(MockProvider):
        async def stream(self, messages, *, tools=None, temperature=None, max_tokens=None):
            seen_prompt.append("\n".join(m.content for m in messages))
            async for ch in super().stream(messages, tools=tools):
                yield ch

    async def _run() -> None:
        rt = Runtime(storage=tmp_path / "rt", enable_adaptation=True)
        agent = Agent(id="adapt-agent", model=Capture(), instructions="base")
        await rt.run(agent, "yo quick check on python rust tradeoffs", session_id="s1")
        await rt.run(agent, "pls keep it short and focus on python benchmarks", session_id="s1")
        rt.close()

    asyncio.run(_run())
    assert len(seen_prompt) == 2
    assert "<user_adaptation" not in seen_prompt[0]
    assert "<user_adaptation" in seen_prompt[1]
    assert "python" in seen_prompt[1]
