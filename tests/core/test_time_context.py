# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: tests/test_time_context.py - Tests/benchmark module (tests/test_time_context.py).

from __future__ import annotations

import pytest

from harness import Agent, Runtime
from harness.core.time_context import TimeContextPlugin, format_duration
from harness.providers.base import ModelResponse
from harness.providers.mock import MockProvider


def test_format_duration_and_refresh_interval() -> None:
    assert format_duration(-100) == "0s"
    assert format_duration(45_000) == "45s"
    assert format_duration(125_000) == "2m 5s"
    assert format_duration(90_061_000) == "1d 1h 1m 1s"

    plugin = TimeContextPlugin(time_zone="Asia/Kolkata", refresh_interval_ms=600_000)
    first = plugin.sample(session_id="s1", step=1, now_ms=1_700_000_000_000)
    assert first is not None
    assert first["source"] == "time-context"
    assert first["form"] == "snapshot"
    assert first["supersedes_earlier"] is True
    assert first["time_zone"] == "Asia/Kolkata"
    assert "Elapsed since the preceding model-visible message: unavailable." in first["text"]

    # Suppressed inside refresh interval
    assert plugin.sample(session_id="s1", step=1, now_ms=1_700_000_060_000) is None

    # Allowed after refresh interval
    second = plugin.sample(session_id="s1", step=2, now_ms=1_700_000_700_000)
    assert second is not None
    assert "Elapsed since the preceding step context: 11m 40s." in second["text"]


@pytest.mark.asyncio
async def test_runtime_emits_context_injection_event() -> None:
    rt = Runtime(time_context=True, time_zone="Asia/Kolkata", time_refresh_interval_ms=0)
    provider = MockProvider(responses=[ModelResponse(content="noted"), ModelResponse(content="ok")])
    agent = Agent(id="clock", model=provider)

    events = []
    rt.event_bus.subscribe(lambda ev: events.append(ev))

    await rt.run(agent, "what time is it?", session_id="s_clock", client_time_zone="Asia/Kolkata")
    inj_events = [e for e in events if e.type == "context.injection" and e.data.get("source") == "time-context"]
    assert len(inj_events) == 1
    data = inj_events[0].data
    assert data["source"] == "time-context"
    assert data["form"] == "snapshot"
    assert data["supersedes_earlier"] is True
    assert data["time_zone"] == "Asia/Kolkata"
    assert data["sections"][0]["name"] == "time-context"
    assert "Time sampled while preparing turn 1, step 1:" in data["sections"][0]["text"]
    assert "<system-reminder>" in provider.calls[0][-1].content

    # Second turn measures elapsed since preceding model-visible message
    await rt.run(agent, "and now?", session_id="s_clock", client_time_zone="Asia/Kolkata")
    inj_events = [e for e in events if e.type == "context.injection" and e.data.get("source") == "time-context"]
    assert len(inj_events) == 2
    assert "unavailable" not in inj_events[1].data["sections"][0]["text"]
    rt.close()
