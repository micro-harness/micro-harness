# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: tests/test_tool_image_forwarding.py - Verify read_file sends images directly to vision models when Mirage is disabled.

from __future__ import annotations

import pathlib

import pytest
from PIL import Image

from harness.core.agent import Agent
from harness.core.runtime import Runtime
from harness.core.types import ToolCall, Usage
from harness.providers.base import ModelResponse
from harness.providers.mock import MockProvider


@pytest.mark.asyncio
async def test_read_file_sends_image_directly_when_mirage_disabled(tmp_path: pathlib.Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    img_path = tmp_path / "sample.png"
    Image.new("RGB", (32, 24), color=(16, 185, 129)).save(img_path)

    seen_images: list[list[str]] = []
    step = {"n": 0}

    def responder(msgs, tools):  # type: ignore[no-untyped-def]
        step["n"] += 1
        for m in msgs:
            if m.images:
                seen_images.append(list(m.images))
        if step["n"] == 1:
            return ModelResponse(
                content="",
                tool_calls=[ToolCall(id="call_img_1", name="read_file", arguments={"path": str(img_path)})],
                usage=Usage(input_tokens=10, output_tokens=5),
            )
        return ModelResponse(content="I see the green 32x24 image.", usage=Usage(input_tokens=20, output_tokens=6))

    rt = Runtime(
        storage=tmp_path / "storage",
        workspace_root=tmp_path,
        enable_coding_tools=True,
        enable_web_tools=False,
        enable_delegation=False,
        mirage_enabled=False,
    )
    monkeypatch.setattr(rt, "model_supports_image", lambda _spec: True)

    agent = Agent(id="vision_test", model=MockProvider(responder=responder), instructions="Inspect files.")
    res = await rt.run(agent, "Read sample.png and describe it.", session_id="sess_img_direct")

    assert res.output == "I see the green 32x24 image."
    assert len(seen_images) == 1
    assert seen_images[0][0].startswith("data:image/png;base64,")


@pytest.mark.asyncio
async def test_vision_503_falls_back_to_mirage_without_terminating(tmp_path: pathlib.Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    img_path = tmp_path / "sheet.png"
    Image.new("RGB", (32, 24), color=(59, 130, 246)).save(img_path)

    step = {"n": 0}
    saw_mirage_text = {"ok": False}

    def responder(msgs, tools):  # type: ignore[no-untyped-def]
        step["n"] += 1
        if step["n"] == 1:
            return ModelResponse(
                content="",
                tool_calls=[ToolCall(id="call_img_503", name="read_file", arguments={"path": str(img_path)})],
                usage=Usage(input_tokens=10, output_tokens=5),
            )
        if any(m.images for m in msgs):
            raise RuntimeError("HTTP Error 503: Service Unavailable: content safety screening is temporarily unavailable")
        if any("visual_artifact" in m.content for m in msgs):
            saw_mirage_text["ok"] = True
        return ModelResponse(content="Recovered via Mirage fallback.", usage=Usage(input_tokens=20, output_tokens=6))

    rt = Runtime(
        storage=tmp_path / "storage",
        workspace_root=tmp_path,
        enable_coding_tools=True,
        enable_web_tools=False,
        enable_delegation=False,
        mirage_enabled=False,
    )
    monkeypatch.setattr(rt, "model_supports_image", lambda _spec: True)

    agent = Agent(id="vision_503_test", model=MockProvider(responder=responder), instructions="Inspect files.")
    res = await rt.run(agent, "Read sheet.png.", session_id="sess_img_503")

    assert res.output == "Recovered via Mirage fallback."
    assert saw_mirage_text["ok"] is True
