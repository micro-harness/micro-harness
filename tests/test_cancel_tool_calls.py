# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: tests/test_cancel_tool_calls.py - Verify Stop / cancel immediately aborts running tool calls.

from __future__ import annotations

import asyncio
import pathlib
import sys
import time

import pytest

from harness.core.agent import Agent
from harness.core.runtime import Runtime
from harness.core.types import ToolCall, Usage
from harness.providers.base import ModelResponse
from harness.providers.mock import MockProvider


@pytest.mark.asyncio
async def test_cancel_session_aborts_running_shell_tool(tmp_path: pathlib.Path) -> None:
    cmd = f'"{sys.executable}" -c "import time; time.sleep(30)"'
    provider = MockProvider(
        responses=[
            ModelResponse(
                content="Running shell command.",
                tool_calls=[ToolCall(id="call_sleep_1", name="run_shell", arguments={"command": cmd})],
                usage=Usage(input_tokens=10, output_tokens=5),
            ),
            ModelResponse(content="Done.", usage=Usage(input_tokens=20, output_tokens=4)),
        ]
    )

    rt = Runtime(
        storage=tmp_path / "storage",
        workspace_root=tmp_path,
        enable_coding_tools=True,
        enable_web_tools=False,
        enable_delegation=False,
    )
    agent = Agent(id="test_cancel", model=provider, instructions="Run shell.")

    async def _cancel_soon() -> None:
        await asyncio.sleep(0.35)
        assert rt.cancel_session("sess_cancel") is True

    t0 = time.monotonic()
    cancel_task = asyncio.create_task(_cancel_soon())
    res = await rt.run(agent, "run long sleep", session_id="sess_cancel")
    await cancel_task
    elapsed = time.monotonic() - t0

    assert res.status == "cancelled"
    assert elapsed < 4.0, f"Expected immediate tool cancellation, took {elapsed:.2f}s"
