# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: tests/test_phase7.py - Tests/benchmark module (tests/test_phase7.py).

from __future__ import annotations

import asyncio
import pathlib

import pytest

from harness import Agent, PermissionMode, Runtime
from harness.core.skills import SkillRegistry
from harness.providers.base import ModelResponse
from harness.providers.mock import MockProvider


@pytest.mark.asyncio
async def test_session_list_fork_and_permission_replay(tmp_path: pathlib.Path) -> None:
    data_dir = tmp_path / "rt7"
    rt1 = Runtime(storage=data_dir, permission_mode="workspace-write")
    agent = Agent(id="a7", model=MockProvider(responses=[ModelResponse(content="hi"), ModelResponse(content="second")]))

    await rt1.run(agent, "turn 1", session_id="s_orig")
    await rt1.set_permission_mode("s_orig", "full-access")
    await rt1.run(agent, "turn 2", session_id="s_orig")

    sessions = rt1.list_sessions()
    assert any(s["session_id"] == "s_orig" for s in sessions)

    fork_id = rt1.fork_session("s_orig", new_session_id="s_fork", up_to_count=2)
    assert fork_id == "s_fork"
    assert len(rt1.memory.recent_session_messages(session_id="s_fork")) == 2
    assert len(rt1.memory.recent_session_messages(session_id="s_orig")) == 4
    rt1.close()

    # Fresh Runtime replays durable permission.mode for s_orig
    rt2 = Runtime(storage=data_dir, permission_mode="read-only")
    assert rt2.get_permission_policy("s_orig").mode == PermissionMode.FULL_ACCESS
    assert rt2.get_permission_policy("s_brand_new").mode == PermissionMode.READ_ONLY
    rt2.close()


@pytest.mark.asyncio
async def test_lazy_skill_registry_emits_context_injection(tmp_path: pathlib.Path) -> None:
    skill_dir = tmp_path / "skills" / "deploy-guide"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        "---\nname: deploy-guide\ndescription: How to ship releases\n---\n\nAlways tag before deploy.\n",
        encoding="utf-8",
    )

    reg = SkillRegistry([tmp_path / "skills"])
    listed = reg.list()
    assert len(listed) == 1
    assert listed[0].name == "deploy-guide"
    assert listed[0].description == "How to ship releases"

    rt = Runtime()
    events = []
    rt.event_bus.subscribe(lambda ev: events.append(ev))
    payload = await reg.activate_and_emit(
        "deploy-guide",
        event_bus=rt.event_bus,
        run_id="r1",
        agent_id="a1",
        session_id="s1",
    )
    assert "Always tag before deploy." in payload["text"]
    inj = [e for e in events if e.type == "context.injection" and e.data["source"] == "skill"]
    assert len(inj) == 1
    assert inj[0].data["name"] == "deploy-guide"
    rt.close()


@pytest.mark.asyncio
async def test_background_job_lifecycle() -> None:
    rt = Runtime()
    events = []
    rt.event_bus.subscribe(lambda ev: events.append(ev))

    async def work():
        await asyncio.sleep(0.02)
        return "done-value"

    rec = await rt.jobs.start("build", work)
    assert rec.status == "running"
    finished = await rt.jobs.wait(rec.id, timeout=2.0)
    assert finished is not None and finished.status == "completed" and finished.result == "done-value"

    async def slow():
        await asyncio.sleep(10)

    rec2 = await rt.jobs.start("slow", slow)
    assert rt.jobs.cancel(rec2.id) is True
    await rt.jobs.wait(rec2.id, timeout=2.0)
    assert rt.jobs.get(rec2.id).status == "cancelled"
    assert any(e.type == "job.updated" for e in events)
    rt.close()
