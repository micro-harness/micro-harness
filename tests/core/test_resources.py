# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: tests/test_resources.py - Tests/benchmark module (tests/test_resources.py).

from __future__ import annotations

import asyncio
import json
import pathlib

from harness.core.events import EventBus
from harness.core.resources import ResourceRecorder, sample_process_resources
from harness.core.types import StreamEvent


def test_sample_process_resources_returns_sane_values() -> None:
    snap = sample_process_resources(include_tracemalloc=False)
    assert snap.wall_ms > 0
    assert snap.cpu_total_ms >= 0
    assert snap.rss_bytes >= 0
    assert snap.peak_rss_bytes >= snap.rss_bytes or snap.peak_rss_bytes == 0
    d = snap.to_dict()
    assert "rss_bytes" in d and "cpu_total_ms" in d


def test_resource_span_records_deltas_and_markdown() -> None:
    rec = ResourceRecorder(track_python_alloc=True)
    with rec.span("alloc_work"):
        buf = [bytearray(1024) for _ in range(256)]
        assert len(buf) == 256

    assert len(rec.records) == 1
    r = rec.records[0]
    assert r.name == "alloc_work"
    assert r.status == "ok"
    assert r.wall_ms >= 0
    assert r.rss_kb > 0
    assert r.py_peak_kb > 200.0
    md = rec.to_markdown()
    assert "| `alloc_work` |" in md


def test_resource_recorder_disabled_is_noop() -> None:
    rec = ResourceRecorder(enabled=False)
    with rec.span("noop"):
        _ = 1 + 1
    assert len(rec.records) == 0
    assert rec.summary() == {"count": 0}


def test_resource_recorder_attaches_to_event_bus_and_writes_jsonl(tmp_path: pathlib.Path) -> None:
    async def _run() -> None:
        bus = EventBus()
        jsonl = tmp_path / "resources.jsonl"
        rec = ResourceRecorder(jsonl_path=jsonl)
        unsub = rec.attach(bus)

        await bus.emit(StreamEvent(type="run.start", run_id="r1", agent_id="a1", session_id="s1"))
        await asyncio.sleep(0.01)
        await bus.emit(StreamEvent(type="token.delta", run_id="r1", agent_id="a1", session_id="s1", data={"delta": "hi"}))
        await bus.emit(StreamEvent(type="tool.call", run_id="r1", agent_id="a1", session_id="s1", data={"name": "read"}))
        await bus.emit(
            StreamEvent(
                type="run.end",
                run_id="r1",
                agent_id="a1",
                session_id="s1",
                data={"status": "completed", "usage": {"input_tokens": 10, "output_tokens": 20, "total_tokens": 30}},
            )
        )
        unsub()

        assert len(rec.records) == 1
        r = rec.records[0]
        assert r.run_id == "r1"
        assert r.ttft_ms > 0
        assert r.tool_calls == 1
        assert r.total_tokens == 30
        assert r.tokens_per_sec > 0

        lines = jsonl.read_text(encoding="utf-8").strip().splitlines()
        assert len(lines) == 1
        parsed = json.loads(lines[0])
        assert parsed["run_id"] == "r1"
        assert parsed["tool_calls"] == 1

        summary = rec.summary()
        assert summary["count"] == 1
        assert summary["total_tokens"] == 30
        assert summary["total_tool_calls"] == 1

    asyncio.run(_run())
