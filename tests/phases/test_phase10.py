# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: tests/test_phase10.py - Tests/benchmark module (tests/test_phase10.py).

from __future__ import annotations

import asyncio

import pytest

from harness import Runtime, tool
from harness.core import ApprovalGate, GoalStore, PlanModeGate, TimeoutPolicy, make_ask_user_tool, make_goal_tools
from harness.core.types import ToolCall
from harness.tools.registry import ToolRegistry


@pytest.mark.asyncio
async def test_goal_store_and_tools() -> None:
    rt = Runtime()
    events = []
    rt.event_bus.subscribe(lambda ev: events.append(ev))
    store = GoalStore()
    up_spec, get_spec = make_goal_tools(store, session_id="s_g", event_bus=rt.event_bus)

    reg = ToolRegistry()
    reg.register(up_spec)
    reg.register(get_spec)

    r1 = await reg.execute(ToolCall(id="1", name="update_goal", arguments={"objective": "Ship v1", "max_rounds": 2}))
    assert r1.ok and "Ship v1" in r1.content
    assert any(e.type == "goal.updated" for e in events)

    rec = store.update("s_g", increment_round=True)
    assert rec.status == "active"
    rec = store.update("s_g", increment_round=True)
    assert rec.status == "failed"

    r2 = await reg.execute(ToolCall(id="2", name="get_goal", arguments={}))
    assert "max_rounds" in r2.content
    rt.close()


@pytest.mark.asyncio
async def test_approval_gate_and_ask_user() -> None:
    @tool(access="write")
    def danger(path: str) -> str:
        return f"modified:{path}"

    rt = Runtime()
    events = []
    rt.event_bus.subscribe(lambda ev: events.append(ev))
    reg = ToolRegistry()
    reg.register(danger)

    allowed_flag = {"v": False}
    gate = ApprovalGate(callback=lambda call, access: allowed_flag["v"])
    dispose = gate.attach(rt.plugins, reg.get_access, event_bus=rt.event_bus, session_id="s_app")

    denied = await reg.execute(ToolCall(id="c1", name="danger", arguments={"path": "a.py"}), plugins=rt.plugins)
    assert not denied.ok and "APPROVAL_DENIED" in (denied.error or "")

    allowed_flag["v"] = True
    ok = await reg.execute(ToolCall(id="c2", name="danger", arguments={"path": "a.py"}), plugins=rt.plugins)
    assert ok.ok and ok.content == "modified:a.py"
    dispose()

    names = [e.type for e in events]
    assert "approval.requested" in names and "approval.resolved" in names

    ask_spec = make_ask_user_tool(lambda q, opts: "Option A", event_bus=rt.event_bus, session_id="s_app")
    reg.register(ask_spec)
    ans = await reg.execute(ToolCall(id="c3", name="ask_user_question", arguments={"question": "Pick one", "options": ["Option A"]}))
    assert ans.ok and "Option A" in ans.content
    rt.close()


@pytest.mark.asyncio
async def test_plan_mode_and_timeout_policy() -> None:
    @tool(access="write")
    def write_x() -> str:
        return "wrote"

    @tool(access="read")
    async def slow_read() -> str:
        await asyncio.sleep(0.5)
        return "late"

    rt = Runtime()
    events = []
    rt.event_bus.subscribe(lambda ev: events.append(ev))
    reg = ToolRegistry()
    reg.register(write_x)
    reg.register(slow_read)

    plan = PlanModeGate(active=True)
    dispose_p = plan.attach(rt.plugins, reg.get_access)
    reg.register(plan.make_exit_tool(event_bus=rt.event_bus, session_id="s_p", approver=lambda md: True))

    blocked = await reg.execute(ToolCall(id="p1", name="write_x", arguments={}), plugins=rt.plugins)
    assert not blocked.ok and "PLAN_MODE_BLOCKED" in (blocked.error or "")

    exited = await reg.execute(ToolCall(id="p2", name="exit_plan_mode", arguments={"plan_markdown": "# Plan\n- Step 1"}))
    assert exited.ok and plan.active is False

    unblocked = await reg.execute(ToolCall(id="p3", name="write_x", arguments={}), plugins=rt.plugins)
    assert unblocked.ok and unblocked.content == "wrote"
    dispose_p()

    timeout_pol = TimeoutPolicy(default_seconds=0.05)
    dispose_t = timeout_pol.attach(rt.plugins, event_bus=rt.event_bus, session_id="s_p")
    timed = await reg.execute(ToolCall(id="t1", name="slow_read", arguments={}), plugins=rt.plugins)
    assert not timed.ok and "TIMEOUT" in (timed.error or "")
    assert any(e.type == "tool.timeout" for e in events)
    dispose_t()
    rt.close()
