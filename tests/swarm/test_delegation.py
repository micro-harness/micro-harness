# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: tests/test_delegation.py - Tests/benchmark module (tests/test_delegation.py).

from __future__ import annotations

import asyncio
import time

from harness import Agent, Runtime, tool
from harness.providers.base import ModelResponse
from harness.providers.mock import MockProvider
from harness.core.types import ToolCall, Usage
from harness.swarm import SubagentDelegator


def test_non_blocking_delegation_parallel_parent_and_wait() -> None:
    async def _run() -> None:
        events: list[str] = []

        # Child takes ~80ms to finish.
        async def slow_child_fn(msgs, tools):
            events.append("child_start")
            await asyncio.sleep(0.08)
            events.append("child_done")
            return ModelResponse(content="CHILD_FACT=42", usage=Usage(input_tokens=5, output_tokens=5))

        class AsyncMockProvider(MockProvider):
            async def complete(self, messages, *, tools=None, temperature=None, max_tokens=None):
                return await slow_child_fn(messages, tools)

            async def stream(self, messages, *, tools=None, temperature=None, max_tokens=None):
                from harness.providers.base import ModelChunk
                resp = await slow_child_fn(messages, tools)
                yield ModelChunk(delta=resp.content, usage=resp.usage, finish_reason="stop")

        @tool
        async def parent_own_work() -> str:
            """Parent runs its own task while child is still executing."""
            events.append("parent_work_start")
            await asyncio.sleep(0.03)
            events.append("parent_work_done")
            return "PARENT_PART=READY"

        rt = Runtime()
        delegator = SubagentDelegator(rt, default_model=AsyncMockProvider())
        step_state = {"n": 0, "tid": ""}

        def parent_responder(msgs, tools):
            step_state["n"] += 1
            if step_state["n"] == 1:
                return ModelResponse(
                    content="",
                    tool_calls=[ToolCall(id="c1", name="spawn_subagent", arguments={"task": "Compute fact", "role": "analyst"})],
                )
            if step_state["n"] == 2:
                # Extract task_id from tool result message
                for m in msgs:
                    if m.name == "spawn_subagent" and "task_id=" in m.content:
                        step_state["tid"] = m.content.split("task_id=", 1)[1].split()[0]
                return ModelResponse(
                    content="",
                    tool_calls=[ToolCall(id="c2", name="parent_own_work", arguments={})],
                )
            if step_state["n"] == 3:
                return ModelResponse(
                    content="",
                    tool_calls=[ToolCall(id="c3", name="wait_for_subagent", arguments={"task_id": step_state["tid"]})],
                )
            return ModelResponse(content="COMBINED: PARENT_PART=READY + CHILD_FACT=42")

        parent = Agent(
            id="parent",
            model=MockProvider(responder=parent_responder),
            tools=(*delegator.tools(), parent_own_work),
        )

        t0 = time.perf_counter()
        res = await rt.run(parent, "Delegate fact computation, do your own work in parallel, then combine.")
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        rt.close()

        assert "CHILD_FACT=42" in res.output
        assert "PARENT_PART=READY" in res.output
        # Prove true overlap: parent started its own work BEFORE child finished!
        assert events.index("child_start") < events.index("parent_work_start") < events.index("child_done")
        # Wait actually waited for the remaining time (~50ms), not 0ms.
        handle = delegator.handles[step_state["tid"]]
        assert handle.status == "completed"
        assert handle.waited_ms >= 20.0
        assert elapsed_ms < 1500.0

    asyncio.run(_run())


def test_early_completion_auto_steers_parent_without_wait() -> None:
    async def _run() -> None:
        injections: list[dict] = []

        # Child finishes fast (~10ms), while parent is busy doing its own work (~50ms).
        async def fast_child_stream(messages, *, tools=None, temperature=None, max_tokens=None):
            from harness.providers.base import ModelChunk
            await asyncio.sleep(0.01)
            yield ModelChunk(delta="EARLY_RESULT=OK-99", usage=Usage(input_tokens=2, output_tokens=3), finish_reason="stop")

        class FastChildProvider(MockProvider):
            async def stream(self, messages, *, tools=None, temperature=None, max_tokens=None):
                async for ch in fast_child_stream(messages, tools=tools):
                    yield ch

        @tool
        async def parent_slow_work() -> str:
            """Parent stays busy longer than child."""
            await asyncio.sleep(0.06)
            return "PARENT_WORK=DONE"

        rt = Runtime()
        delegator = SubagentDelegator(rt, default_model=FastChildProvider())
        unhook = delegator.attach(rt, parent_session_id="sess_steer")
        unsub = rt.event_bus.subscribe(
            lambda ev: injections.append(ev.data) if ev.type == "context.injection" and ev.data.get("source") == "subagent-result" else None
        )

        seen_steered: list[str] = []
        state = {"step": 0}

        def parent_responder(msgs, tools):
            state["step"] += 1
            for m in msgs:
                if "<subagent_completion" in m.content:
                    seen_steered.append(m.content)
            if state["step"] == 1:
                return ModelResponse(
                    content="",
                    tool_calls=[ToolCall(id="c1", name="spawn_subagent", arguments={"task": "Fast work", "role": "scout", "label": "scout-1"})],
                )
            if state["step"] == 2:
                return ModelResponse(
                    content="",
                    tool_calls=[ToolCall(id="c2", name="parent_slow_work", arguments={})],
                )
            # Step 3 never calls wait_for_subagent: it already received the steered block!
            return ModelResponse(content="DONE_WITH_STEERING" if seen_steered else "MISSING_STEERING")

        parent = Agent(
            id="parent",
            model=MockProvider(responder=parent_responder),
            tools=(*delegator.tools(), parent_slow_work),
        )

        res = await rt.run(parent, "Spawn fast child, do slow work, use steered result.", session_id="sess_steer")
        unsub()
        unhook()
        rt.close()

        assert res.output == "DONE_WITH_STEERING"
        assert len(seen_steered) == 1
        assert "EARLY_RESULT=OK-99" in seen_steered[0]
        assert len(injections) == 1
        assert injections[0]["labels"] == ["scout-1"]
        # Second drain is empty (no duplicate delivery)
        assert delegator.drain_completed() == []

    asyncio.run(_run())


def test_post_turn_completion_picked_up_on_next_turn() -> None:
    async def _run() -> None:
        class DelayedChild(MockProvider):
            async def stream(self, messages, *, tools=None, temperature=None, max_tokens=None):
                from harness.providers.base import ModelChunk
                await asyncio.sleep(0.05)
                yield ModelChunk(delta="LATE_RESULT=ABC", usage=Usage(input_tokens=2, output_tokens=3), finish_reason="stop")

        rt = Runtime()
        delegator = SubagentDelegator(rt, default_model=DelayedChild())
        unhook = delegator.attach(rt, parent_session_id="sess_post")
        turn = {"n": 0}
        saw_late = {"ok": False}

        def parent_responder(msgs, tools):
            turn["n"] += 1
            if any("LATE_RESULT=ABC" in m.content for m in msgs):
                saw_late["ok"] = True
            if turn["n"] == 1:
                return ModelResponse(
                    content="",
                    tool_calls=[ToolCall(id="c1", name="spawn_subagent", arguments={"task": "Slow task", "role": "worker"})],
                )
            if turn["n"] == 2:
                return ModelResponse(content="Finished turn 1 without waiting.")
            return ModelResponse(content="Picked up late result on turn 2!" if saw_late["ok"] else "Missed it")

        parent = Agent(id="parent", model=MockProvider(responder=parent_responder), tools=delegator.tools())
        await rt.run(parent, "Turn 1", session_id="sess_post")
        # Wait for the child to finish AFTER turn 1 has already ended.
        await asyncio.sleep(0.09)
        res2 = await rt.run(parent, "Turn 2", session_id="sess_post")
        unhook()
        rt.close()

        assert saw_late["ok"] is True
        assert res2.output == "Picked up late result on turn 2!"

    asyncio.run(_run())
