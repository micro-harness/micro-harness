# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: tests/test_optimizations.py - Tests for HTTP keep-alive pool, cache-stable tool ordering, and streaming tool pre-execution.

from __future__ import annotations

import asyncio
import pathlib
from collections.abc import AsyncIterator
from typing import Any

import pytest

from harness.core.agent import Agent
from harness.core.runtime import Runtime
from harness.core.types import Message, ToolCall
from harness.providers.base import ModelChunk
from harness.providers.transports import _KeepAlivePool
from harness.tools.base import tool as make_tool
from harness.tools.registry import ToolRegistry


def test_keep_alive_pool_reuses_and_evicts() -> None:
    pool = _KeepAlivePool(max_per_host=2, idle_ttl_s=60.0)
    conn1, reused1 = pool.acquire("http", "127.0.0.1", 80, 5.0)
    assert reused1 is False
    class _DummySock:
        def settimeout(self, t: float) -> None:
            self.t = t

    conn1.sock = _DummySock()  # type: ignore[assignment]
    pool.release("http", "127.0.0.1", 80, conn1)
    assert pool.stats() == {"http://127.0.0.1:80": 1}

    conn2, reused2 = pool.acquire("http", "127.0.0.1", 80, 5.0)
    assert reused2 is True
    assert conn2 is conn1
    conn2.sock = None  # prevent real close on dummy object


def test_registry_schemas_preserve_cache_stable_order() -> None:
    reg = ToolRegistry()

    @make_tool(name="core_b", description="core b")
    def core_b() -> str:
        return "b"

    @make_tool(name="def_z", description="deferred z", defer_loading=True)
    def def_z() -> str:
        return "z"

    @make_tool(name="core_a", description="core a")
    def core_a() -> str:
        return "a"

    @make_tool(name="def_a", description="deferred a", defer_loading=True)
    def def_a() -> str:
        return "a"

    reg.register(core_b)
    reg.register(def_z)
    reg.register(core_a)
    reg.register(def_a)

    before = [s["function"]["name"] for s in reg.schemas()]
    assert before == ["core_b", "core_a"]

    reg.activate_deferred(["def_a"])
    mid = [s["function"]["name"] for s in reg.schemas()]
    assert mid == ["core_b", "core_a", "def_a"]

    reg.activate_deferred(["def_z"])
    after = [s["function"]["name"] for s in reg.schemas()]
    # Prefix must remain strictly identical for KV-cache hits
    assert after[:3] == mid
    assert after == ["core_b", "core_a", "def_a", "def_z"]


@pytest.mark.asyncio
async def test_streaming_tool_pre_execution_overlaps_llm_stream(tmp_path: pathlib.Path) -> None:
    events: list[str] = []

    @make_tool(name="fast_read", description="read only", access="read", is_concurrency_safe=True)
    async def fast_read(x: str) -> str:
        events.append("tool_start")
        await asyncio.sleep(0.01)
        events.append("tool_end")
        return f"val:{x}"

    class _TwoStepProvider:
        def __init__(self) -> None:
            self.step = 0

        async def stream(
            self,
            messages: list[Message],
            *,
            tools: list[dict[str, Any]] | None = None,
            **kwargs: Any,
        ) -> AsyncIterator[ModelChunk]:
            self.step += 1
            if self.step == 1:
                events.append("emit_tool_call")
                yield ModelChunk(tool_calls=[ToolCall(id="tc1", name="fast_read", arguments={"x": "42"})])
                # Allow pre-executed read-only tool to start while stream is still open
                await asyncio.sleep(0.05)
                events.append("stream_chunk_2")
                yield ModelChunk(delta="")
            else:
                yield ModelChunk(delta="Final: val:42")

    rt = Runtime(storage=tmp_path)
    try:
        agent = Agent(id="opt", model=_TwoStepProvider(), tools=(fast_read,))
        res = await rt.run(agent, "run fast_read", session_id="s_opt")
        assert res.output == "Final: val:42"
        # Tool started BEFORE the LLM stream finished chunk 2!
        assert events.index("tool_start") < events.index("stream_chunk_2")
    finally:
        rt.close()


@pytest.mark.asyncio
async def test_schedule_wakeup_is_non_blocking_and_fires_proactive_turn(tmp_path: pathlib.Path) -> None:
    import time
    from harness.providers.base import ModelResponse
    from harness.providers.mock import MockProvider

    rt = Runtime(storage=tmp_path)
    try:
        agent = Agent(
            id="wk_agent",
            model=MockProvider([ModelResponse(content="Time to drink water!")]),
        )
        rt._session_agents["s_wk"] = agent
        t0 = time.perf_counter()
        info = rt.schedule_session_wakeup("s_wk", delay_seconds=1.0, prompt="Remind user to drink water")
        elapsed = time.perf_counter() - t0
        # Must return immediately, not block for delay_seconds
        assert elapsed < 0.25
        assert "Next wakeup scheduled for" in info["message"]

        # Wait slightly over 1s for background wakeup turn to fire
        await asyncio.sleep(1.35)
        msgs = rt.memory.recent_session_messages(session_id="s_wk", limit=10) if rt.memory else []
        assert any("Time to drink water!" in (m.content or "") for m in msgs)
    finally:
        rt.close()


@pytest.mark.asyncio
async def test_automation_forgiving_aliases_and_flat_params(tmp_path: pathlib.Path) -> None:
    from harness.core.automations import AutomationManager

    mgr = AutomationManager(storage_dir=tmp_path)
    # Test forgiving legacy JSON aliases that previously took 6 retries
    r1 = mgr.create(
        name="water-alias",
        trigger={"type": "delay", "seconds": 120},
        action={"type": "send_message", "message": "Drink water!"},
        session_id="s1",
    )
    assert r1.trigger["type"] == "at"
    assert r1.action["type"] == "prompt"
    assert r1.action["prompt"] == "Drink water!"

    r2 = mgr.create(
        name="every-alias",
        trigger={"type": "every", "interval": "2m"},
        action={"type": "prompt", "prompt": "Ping"},
        session_id="s1",
    )
    assert r2.trigger["every"] == "2m"

    # Test flat tool parameters (zero nested JSON)
    rt = Runtime(storage=tmp_path)
    try:
        (auto_tool,) = mgr.tools(runtime=rt, session_id="s1")
        out = await auto_tool.fn(
            action="create",
            name="flat reminder",
            schedule="in 2 minutes",
            prompt="Time to drink water!",
            recurring=False,
        )
        assert '"name": "flat reminder"' in out
        assert '"type": "at"' in out
    finally:
        rt.close()


@pytest.mark.asyncio
async def test_ask_user_question_full_flow_and_validation() -> None:
    from harness.core.events import EventBus
    from harness.tools.interaction import make_interaction_tools, resolve_pending_question

    eb = EventBus()
    (ask_spec, _secret_spec) = make_interaction_tools(
        event_bus=eb,
        run_id="r_q1",
        agent_id="a1",
        session_id="s_q1",
        wait_for_answer=True,
        timeout_s=5.0,
    )
    # CRITICAL: must NOT be concurrency-safe so streaming pre-exec never fires it early
    assert ask_spec.effective_concurrency_safe() is False

    # Uniqueness validation rejects duplicate option labels
    dup_err = await ask_spec.fn(
        questions=[
            {
                "question": "Pick one?",
                "header": "Choice",
                "options": [
                    {"label": "Same", "description": "d1"},
                    {"label": "Same", "description": "d2"},
                ],
                "multiSelect": False,
            }
        ]
    )
    assert dup_err.startswith("ERROR:")

    # Full blocking ask -> answer -> exact AskUserQuestion tool_result format
    task = asyncio.create_task(
        ask_spec.fn(
            questions=[
                {
                    "question": "What's your go-to drink?",
                    "header": "Hydration",
                    "options": [
                        {"label": "Plain water", "description": "H2O"},
                        {"label": "Sparkling water", "description": "Bubbly"},
                    ],
                    "multiSelect": False,
                }
            ]
        )
    )
    await asyncio.sleep(0.05)
    q_evs = [e for e in eb.replay_since(0) if e.type == "ui.question"]
    assert len(q_evs) == 1
    qid = q_evs[0].data["question_id"]
    assert len(q_evs[0].data["questions"]) == 1

    ok = resolve_pending_question(qid, {"answers": {"What's your go-to drink?": "Plain water"}})
    assert ok is True
    result_text = await task
    assert 'User has answered your questions: "What\'s your go-to drink?"="Plain water".' in result_text
    assert "You can now continue with the user's answers in mind." in result_text
