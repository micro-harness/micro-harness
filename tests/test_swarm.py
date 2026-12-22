# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: tests/test_swarm.py - Tests/benchmark module (tests/test_swarm.py).

from __future__ import annotations

import asyncio

import pytest

from harness import Agent, Runtime, Swarm
from harness.providers.base import ModelResponse
from harness.providers.mock import MockProvider
from harness.swarm import (
    DEFAULT_RECENT_CAP,
    MAX_ANCESTOR_HOPS,
    LogicalAgentRegistry,
    SwarmError,
    TaskBoard,
    TaskNode,
    TaskStatus,
)


def test_registry_2000_agents_bounds_and_pause() -> None:
    reg = LogicalAgentRegistry(max_agents=5_000, recent_cap=DEFAULT_RECENT_CAP)
    ids = [reg.spawn(agent_id="worker").id for _ in range(2_000)]
    assert reg.active_count == 2_000

    # Terminate 250 agents -> recent FIFO stays capped at DEFAULT_RECENT_CAP (200)
    for lid in ids[:250]:
        reg.terminate(lid)
    assert reg.active_count == 1_750
    assert reg.recent_count == DEFAULT_RECENT_CAP

    # Spawn pause gate blocks new spawns cleanly
    reg.set_spawn_paused(True)
    with pytest.raises(SwarmError) as exc:
        reg.spawn(agent_id="blocked")
    assert exc.value.code == "SWARM_SPAWN_PAUSED"
    reg.set_spawn_paused(False)

    # Ancestor depth cap enforced
    parent = reg.spawn(agent_id="root").id
    for i in range(MAX_ANCESTOR_HOPS):
        parent = reg.spawn(agent_id=f"d{i}", parent_id=parent).id
    with pytest.raises(SwarmError) as exc2:
        reg.spawn(agent_id="too_deep", parent_id=parent)
    assert exc2.value.code == "SWARM_MAX_DEPTH"


def test_task_board_cas_deps_and_overlap() -> None:
    board = TaskBoard(max_tasks=10)
    t1 = board.add("A", "do a", task_id="t1", write_scope=("src/app.py",))
    t2 = board.add("B", "do b", task_id="t2", depends_on=("t1",), write_scope=("src/app.py",))
    t3 = board.add("C", "do c", task_id="t3", write_scope=("src/app.py",))

    # Blocked by unfinished dependency
    with pytest.raises(SwarmError) as exc:
        board.claim("t2", "w1")
    assert exc.value.code == "TEAM_TASK_BLOCKED"

    c1 = board.claim("t1", "w1", expected_revision=t1.revision)
    # Stale revision rejected
    with pytest.raises(SwarmError) as exc2:
        board.complete("t1", "bad", expected_revision=t1.revision - 1)
    assert exc2.value.code == "TEAM_TASK_CONFLICT"

    # Overlapping write_scope emits advisory warning without blocking
    c3 = board.claim("t3", "w2", expected_revision=t3.revision)
    assert c3.warnings and "src/app.py" in c3.warnings[0]

    board.complete("t1", "done-a", expected_revision=c1.revision)
    c2 = board.claim("t2", "w3", expected_revision=t2.revision)
    assert c2.status == TaskStatus.IN_PROGRESS


@pytest.mark.asyncio
async def test_swarm_dag_concurrency_cap_and_mailbox() -> None:
    rt = Runtime()
    swarm = Swarm(rt, max_concurrency=10)

    def responder(messages, tools):
        text = messages[-1].content
        if "FAIL_ONCE" in text and not hasattr(responder, "failed_once"):
            responder.failed_once = True  # type: ignore[attr-defined]
            raise RuntimeError("transient worker error")
        return ModelResponse(content=f"ok:{text[:40]}")

    worker = Agent(id="worker", model=MockProvider(responder=responder))
    swarm.register_agent(worker)
    swarm.send_message("lead", "worker", "Remember style guide")

    tasks = [TaskNode(id=f"p_{i}", title=f"parallel-{i}", prompt=f"item {i}") for i in range(40)]
    tasks.append(TaskNode(id="retry_task", title="retry", prompt="FAIL_ONCE"))
    tasks.append(TaskNode(id="agg", title="aggregate", prompt="synth", depends_on=("p_0", "retry_task")))

    res = await swarm.run_dag(tasks, default_agent=worker)
    assert res.peak_concurrency <= 10
    assert res.failed_tasks == []
    assert "agg" in res.results
    assert res.tasks["retry_task"].attempts == 2
    assert res.total_agents_registered >= 42
    rt.close()
