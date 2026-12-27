# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: tests/test_phase3.py - Tests/benchmark module (tests/test_phase3.py).

from __future__ import annotations

import json
import pathlib

import pytest

from harness import Agent, Runtime
from harness.core.compaction import ContextCompactor
from harness.core.types import Message, Role, RunStatus
from harness.providers.base import ModelResponse
from harness.providers.mock import MockProvider


@pytest.mark.asyncio
async def test_rule_based_consolidation(tmp_path: pathlib.Path) -> None:
    rt = Runtime(storage=tmp_path / "rt")
    agent = Agent(id="worker", model=MockProvider(responses=[ModelResponse(content="Done. MicroHarness uses SQLite.")]))
    await rt.run(agent, "We decided to build MicroHarness using Python.", session_id="s_cons")

    events = []
    rt.event_bus.subscribe(lambda ev: events.append(ev.type))

    report = await rt.consolidate(agent, session_id="s_cons")
    assert report is not None
    assert report.mode == "rule"
    assert report.entities_added >= 2
    assert report.relations_added >= 1
    assert report.episodes_added == 1
    assert "memory.consolidated" in events

    sc = rt.memory.scope(agent_id="worker", session_id="s_cons")
    assert sc.get_session_summary() != ""
    ctx, _ = sc.build_context("MicroHarness SQLite")
    assert "MicroHarness" in ctx
    rt.close()


@pytest.mark.asyncio
async def test_llm_assisted_consolidation(tmp_path: pathlib.Path) -> None:
    payload = {
        "summary": "Selected Qwen 4 on NVIDIA NIM for live benchmarking.",
        "entities": [
            {"name": "Qwen4", "type": "model", "attributes": {"size": "35B"}},
            {"name": "NvidiaNIM", "type": "provider", "attributes": {}},
        ],
        "relations": [{"src": "Qwen4", "rel": "HOSTED_ON", "dst": "NvidiaNIM"}],
        "lessons": ["Enable stream_options.include_usage for live token counts"],
    }
    consolidator_llm = MockProvider(responses=[ModelResponse(content=json.dumps(payload))])
    rt = Runtime(storage=tmp_path / "rt_llm")
    agent = Agent(id="worker", model=MockProvider(responses=[ModelResponse(content="Noted.")]))
    await rt.run(agent, "Let's benchmark Qwen4 on NvidiaNIM.", session_id="s_llm")

    report = await rt.consolidate(agent, session_id="s_llm", provider=consolidator_llm)
    assert report.mode == "llm"
    assert report.entities_added == 2
    assert report.relations_added == 1
    assert report.episodes_added == 1

    ctx, _ = rt.memory.scope(agent_id="worker", session_id="other").build_context("Qwen4 NvidiaNIM")
    assert "HOSTED_ON" in ctx
    assert "35B" in ctx
    rt.close()


@pytest.mark.asyncio
async def test_context_compactor_preserves_head_and_recent() -> None:
    compactor = ContextCompactor(max_tokens=40, keep_recent=2, summary_chars=400)
    msgs = [Message(role=Role.SYSTEM, content="You are concise.")]
    for i in range(10):
        msgs.append(Message(role=Role.USER, content=f"Long message number {i} " + ("word " * 10)))

    compacted = compactor.compact(msgs)
    assert compactor.compaction_count == 1
    assert compacted[0].role == Role.SYSTEM
    assert compacted[0].content == "You are concise."
    assert "Compacted 8 earlier messages" in compacted[1].content
    assert len(compacted) == 4  # system head + summary + 2 recent


@pytest.mark.asyncio
async def test_proactive_event_triggers_and_disposer() -> None:
    rt = Runtime()
    agent = Agent(id="watcher", model=MockProvider(responses=[ModelResponse(content="Analyzed change.")]))

    async def on_file_change(runtime, ag, event):
        return await runtime.run(ag, f"Analyze {event['path']}", event=event)

    dispose = rt.on_event("file_changed", agent, on_file_change)
    results = await rt.emit_trigger("file_changed", {"path": "src/main.py"})
    assert len(results) == 1
    assert results[0].status == RunStatus.COMPLETED
    assert results[0].output == "Analyzed change."

    dispose()
    results_after = await rt.emit_trigger("file_changed", {"path": "src/other.py"})
    assert results_after == []
    rt.close()
