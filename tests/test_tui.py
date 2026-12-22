# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: tests/test_tui.py - Tests/benchmark module (tests/test_tui.py).

from __future__ import annotations

import pathlib

import pytest

from harness import Runtime
from harness.providers.base import ModelResponse
from harness.providers.mock import MockProvider
from harness.tui import HarnessTUI


@pytest.mark.asyncio
async def test_tui_banner_commands_and_stream(tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]) -> None:
    rt = Runtime(
        storage=tmp_path / "tui_rt",
        time_context=True,
        time_refresh_interval_ms=0,
        enable_todo=True,
    )
    tui = HarnessTUI(rt, model="mock:default", session_id="s_tui", use_color=False)
    tui.agent = tui.agent.with_model(MockProvider(responses=[ModelResponse(content="Hello from TUI!")]))

    banner = tui.render_banner()
    assert "micro-harness TUI" in banner
    assert "s_tui" in banner

    await tui.run_prompt("hi")
    out = capsys.readouterr().out
    assert "Context injection · time-context" in out
    assert "Hello from TUI!" in out
    assert "completed" in out

    assert await tui.handle_command("/permission read-only") is True
    assert str(rt.get_permission_policy("s_tui").mode) == "read-only"
    assert await tui.handle_command("/mirage on") is True
    assert rt.mirage.enabled is True
    assert await tui.handle_command("/providers nvidia") is True
    assert "nvidia" in capsys.readouterr().out
    assert await tui.handle_command("/consolidate") is True
    assert await tui.handle_command("/exit") is False
    rt.close()
