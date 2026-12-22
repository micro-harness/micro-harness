# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/swarm/orchestrator.py - Lightweight Swarm orchestrator with bounded asyncio concurrency and mailbox messaging.

"""Lightweight Swarm orchestrator with bounded asyncio concurrency and mailbox messaging."""

from __future__ import annotations

import asyncio
from collections import defaultdict, deque
import time
from typing import Any

from ..core.agent import Agent
from ..core.runtime import Runtime
from ..core.types import RunStatus, StreamEvent, new_id
from .models import AgentMessage, SwarmResult, TaskNode, TaskStatus
from .registry import LogicalAgentRegistry
from .task_board import TaskBoard


class Swarm:
    """Executes thousands of logical agents over a bounded async worker pool."""

    def __init__(
        self,
        runtime: Runtime,
        *,
        max_concurrency: int = 16,
        max_agents: int = 10_000,
        max_tasks: int = 10_000,
        recent_cap: int = 200,
    ) -> None:
        self.runtime = runtime
        self.max_concurrency = max(1, max_concurrency)
        self.registry = LogicalAgentRegistry(max_agents=max_agents, recent_cap=recent_cap)
        self.board = TaskBoard(max_tasks=max_tasks)
        self._agents: dict[str, Agent] = {}
        self._mailboxes: dict[str, deque[AgentMessage]] = defaultdict(lambda: deque(maxlen=128))

    def register_agent(self, agent: Agent) -> None:
        self._agents[agent.id] = agent
        self.runtime.attach(agent)

    def send_message(self, sender_id: str, recipient_id: str, content: str, **metadata: Any) -> AgentMessage:
        msg = AgentMessage(
            id=new_id("msg"),
            sender_id=sender_id,
            recipient_id=recipient_id,
            content=content,
            metadata=metadata,
        )
        self._mailboxes[recipient_id].append(msg)
        return msg

    def drain_messages(self, recipient_id: str) -> list[AgentMessage]:
        box = self._mailboxes.get(recipient_id)
        if not box:
            return []
        items = list(box)
        box.clear()
        return items

    async def _emit(self, event_type: str, data: dict[str, Any], *, agent_id: str = "swarm") -> None:
        await self.runtime.event_bus.emit(
            StreamEvent(
                type=event_type,
                run_id="swarm",
                agent_id=agent_id,
                session_id="swarm",
                data=data,
                durable=False,
            )
        )

    async def run_dag(
        self,
        tasks: list[TaskNode] | None = None,
        *,
        default_agent: Agent | None = None,
    ) -> SwarmResult:
        """Execute all tasks respecting DAG dependencies and `max_concurrency`."""
        t0 = time.perf_counter()
        if default_agent is not None:
            self.register_agent(default_agent)
        if tasks:
            for tn in tasks:
                if self.board.get(tn.id) is None:
                    self.board.add(
                        tn.title,
                        tn.prompt,
                        task_id=tn.id,
                        agent_id=tn.agent_id,
                        depends_on=tn.depends_on,
                        write_scope=tn.write_scope,
                        max_retries=tn.max_retries,
                    )

        sem = asyncio.Semaphore(self.max_concurrency)
        active = 0
        peak = 0
        results: dict[str, str] = {}
        failed: list[str] = []
        in_flight: dict[str, asyncio.Task[None]] = {}
        total_spawned = 0

        async def _run_task(node: TaskNode) -> None:
            nonlocal active, peak, total_spawned
            agent = self._agents.get(node.agent_id or "") or default_agent
            if agent is None:
                self.board.fail(node.id, f"No agent registered for {node.agent_id!r}", retry=False)
                failed.append(node.id)
                return

            state = self.registry.spawn(agent_id=agent.id, role=node.title)
            total_spawned += 1
            claimed = self.board.claim(node.id, state.id, expected_revision=node.revision)
            await self._emit(
                "swarm.task_started",
                {"task_id": claimed.id, "instance_id": state.id, "warnings": claimed.warnings},
                agent_id=agent.id,
            )

            # Inject outputs of completed dependencies as compact context prefix
            dep_lines = [
                f"[{d}]: {results[d][:400]}"
                for d in claimed.depends_on
                if d in results
            ]
            inbox = self.drain_messages(agent.id)
            inbox_lines = [f"[from {m.sender_id}]: {m.content[:200]}" for m in inbox]
            prompt = claimed.prompt
            prefix_parts = []
            if dep_lines:
                prefix_parts.append("Upstream results:\n" + "\n".join(dep_lines))
            if inbox_lines:
                prefix_parts.append("Messages:\n" + "\n".join(inbox_lines))
            if prefix_parts:
                prompt = "\n\n".join(prefix_parts) + f"\n\nTask:\n{prompt}"

            async with sem:
                active += 1
                if active > peak:
                    peak = active
                try:
                    res = await self.runtime.run(agent, prompt, session_id=f"swarm_{state.id}")
                    if res.status == RunStatus.COMPLETED:
                        self.board.complete(claimed.id, res.output, expected_revision=claimed.revision)
                        results[claimed.id] = res.output
                        self.registry.terminate(state.id, status="completed")
                        await self._emit("swarm.task_completed", {"task_id": claimed.id, "instance_id": state.id}, agent_id=agent.id)
                    else:
                        err = res.error or f"status={res.status}"
                        updated = self.board.fail(claimed.id, err, retry=True, expected_revision=claimed.revision)
                        self.registry.terminate(state.id, status="failed")
                        if updated.status == TaskStatus.FAILED:
                            failed.append(claimed.id)
                        else:
                            await asyncio.sleep(0.01 * (2 ** (updated.attempts - 1)))
                except Exception as exc:
                    updated = self.board.fail(claimed.id, str(exc), retry=True, expected_revision=claimed.revision)
                    self.registry.terminate(state.id, status="failed")
                    if updated.status == TaskStatus.FAILED:
                        failed.append(claimed.id)
                    else:
                        await asyncio.sleep(0.01 * (2 ** (updated.attempts - 1)))
                finally:
                    active -= 1

        while True:
            all_tasks = self.board.all()
            pending = [t for t in all_tasks.values() if t.status == TaskStatus.PENDING and t.id not in in_flight]
            for node in pending:
                if self.board.unblocked_dependencies(node):
                    in_flight[node.id] = asyncio.create_task(_run_task(node))

            if not in_flight:
                break

            done, _ = await asyncio.wait(in_flight.values(), return_when=asyncio.FIRST_COMPLETED)
            for tid, task in list(in_flight.items()):
                if task in done:
                    del in_flight[tid]

        elapsed_ms = (time.perf_counter() - t0) * 1000
        return SwarmResult(
            results=results,
            tasks=self.board.all(),
            peak_concurrency=peak,
            total_agents_registered=total_spawned,
            failed_tasks=failed,
            elapsed_ms=round(elapsed_ms, 2),
        )
