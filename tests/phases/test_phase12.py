# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: tests/test_phase12.py - Tests/benchmark module (tests/test_phase12.py).

from __future__ import annotations

import pathlib

import pytest

from harness.core.checkpoints import CheckpointStore, ProjectionCache
from harness.core.config import HarnessConfig, load_config, save_config
from harness.core.telemetry import TelemetryRecorder


def test_config_json_and_toml(tmp_path: pathlib.Path) -> None:
    cfg = HarnessConfig(
        model="nvidia:qwen/qwen4-35b-a3b",
        permission_mode="read-only",
        time_context=True,
        mirage_enabled=True,
    )
    json_path = save_config(cfg, tmp_path / "harness.json")
    loaded_j = load_config(json_path)
    assert loaded_j.model == "nvidia:qwen/qwen4-35b-a3b"
    assert loaded_j.permission_mode == "read-only"
    assert loaded_j.mirage_enabled is True

    toml_path = tmp_path / "harness.toml"
    toml_path.write_text(
        '[harness]\nmodel = "groq:llama-3.3-70b"\nenable_todo = true\nspill_threshold_bytes = 4096\n',
        encoding="utf-8",
    )
    loaded_t = load_config(toml_path)
    assert loaded_t.model == "groq:llama-3.3-70b"
    assert loaded_t.enable_todo is True
    assert loaded_t.spill_threshold_bytes == 4096


def test_telemetry_opt_in_and_disable_env(monkeypatch: pytest.MonkeyPatch) -> None:
    exported: list[list[dict]] = []
    rec_off = TelemetryRecorder(enabled=False, exporter=exported.append)
    rec_off.record("step", run_id="r1")
    assert rec_off.buffered_count() == 0
    assert rec_off.flush_on_feedback() == 0

    rec_on = TelemetryRecorder(enabled=True, exporter=exported.append)
    rec_on.record("step", run_id="r1", session_id="s1")
    assert rec_on.buffered_count() == 1
    assert exported == []
    assert rec_on.flush_on_feedback() == 1
    assert len(exported) == 1

    monkeypatch.setenv("MICRO_HARNESS_TELEMETRY_DISABLED", "1")
    rec_env = TelemetryRecorder(enabled=True, exporter=exported.append)
    assert rec_env.enabled is False


def test_projection_cache_throttle_and_checkpoints(tmp_path: pathlib.Path) -> None:
    cache = ProjectionCache(tmp_path / "proj.json", write_every_events=3, write_interval_seconds=60.0)
    assert cache.update("s1", {"title": "First"}, now=10.0) is False
    assert cache.update("s1", {"title": "Updated"}, now=11.0) is False
    assert cache.update("s2", {"title": "Second"}, now=12.0) is True
    assert cache.flush_count == 1

    reloaded = ProjectionCache(tmp_path / "proj.json").load()
    assert reloaded["s1"]["title"] == "Updated"
    assert reloaded["s2"]["title"] == "Second"

    ck = CheckpointStore(tmp_path / "ck")
    ck.save("run_42", {"step": 5, "output": "partial"})
    loaded = ck.load("run_42")
    assert loaded is not None and loaded["state"]["step"] == 5
    assert ck.delete("run_42") is True
    assert ck.load("run_42") is None
