# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: tests/test_automations.py - Tests for OpenCode-style AutomationManager.

from __future__ import annotations

import asyncio
import pathlib
import time

from harness import Agent, Runtime
from harness.core.automations import AutomationManager, compute_next_due, next_cron_timestamp, parse_duration_seconds
from harness.providers.mock import MockProvider


def test_duration_and_cron_trigger_parsing() -> None:
    assert parse_duration_seconds("30s") == 30.0
    assert parse_duration_seconds("in 20 minutes") == 1200.0
    assert parse_duration_seconds("2 hours") == 7200.0

    due_at = compute_next_due({"type": "at", "at": "in 5 minutes"}, now_ts=1000.0)
    assert due_at == 1300.0

    nxt = next_cron_timestamp("0 9 * * *", after_ts=time.time())
    assert nxt > time.time()


def test_automation_lifecycle_persistence_and_execution(tmp_path: pathlib.Path) -> None:
    async def _run() -> None:
        rt = Runtime(storage=tmp_path / "rt", enable_automations=True)
        agent = Agent(id="auto-agent", model=MockProvider(), instructions="ok")
        rt.attach(agent)

        rec = rt.automations.create(
            name="Quick Ping",
            trigger={"type": "every", "every": "10m"},
            action={"type": "prompt", "prompt": "Say hi"},
        )
        assert rec.status == "active"

        # Pause & resume
        rt.automations.pause(rec.id)
        assert rt.automations.get(rec.id).status == "paused"
        rt.automations.resume(rec.id)
        assert rt.automations.get(rec.id).status == "active"

        # Run now keeps schedule intact
        old_due = rt.automations.get(rec.id).next_due_at
        ran = await rt.automations.execute_one(rec.id, runtime=rt, agent=agent, reschedule=False)
        assert ran.run_count == 1
        assert ran.last_outcome == "completed"
        assert ran.next_due_at == old_due

        # Persistence across reload
        mgr2 = AutomationManager(tmp_path / "rt")
        assert len(mgr2.list()) == 1
        assert mgr2.get(rec.id).run_count == 1

        # Delete
        assert rt.automations.delete(rec.id) is True
        assert rt.automations.list() == []
        rt.close()

    asyncio.run(_run())
