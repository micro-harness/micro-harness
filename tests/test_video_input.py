# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: tests/test_video_input.py - Verify native video input detection, transport encoding, and read_file forwarding.

from __future__ import annotations

import pathlib

import pytest

from harness.core.agent import Agent
from harness.core.runtime import Runtime
from harness.core.types import Message, Role, ToolCall, Usage
from harness.providers.base import ModelResponse, ModelSpec
from harness.providers.catalog import get_provider
from harness.providers.mock import MockProvider
from harness.providers.transports import OpenAICompatTransport


def test_catalog_detects_native_video_models() -> None:
    rt = Runtime()
    assert rt.model_supports_video("nvidia/nvidia/nemotron-3.5-super-vl-120b-a12b") is True
    assert rt.model_supports_video("google/gemini-2.5-pro") is True
    assert rt.model_supports_video("google/gemini-3-flash") is True
    assert rt.model_supports_video("mock/echo") is False
    assert rt.model_supports_video(ModelSpec(id="custom-video", supports_video=True)) is True
    assert rt.model_supports_video(ModelSpec(id="custom-text", supports_video=False)) is False


def test_openai_compat_encodes_video_url() -> None:
    nvidia = get_provider("nvidia")
    assert nvidia is not None
    transport = OpenAICompatTransport(nvidia, model_id="nvidia/nemotron-3.5-super-vl-120b-a12b", api_key="test")
    msg = Message(
        role=Role.USER,
        content="Watch this clip",
        videos=["data:video/mp4;base64,AAAA"],
    )
    encoded = transport._format_messages([msg])
    assert len(encoded) == 1
    assert encoded[0]["role"] == "user"
    assert encoded[0]["content"] == [
        {"type": "text", "text": "Watch this clip"},
        {"type": "video_url", "video_url": {"url": "data:video/mp4;base64,AAAA"}},
    ]


@pytest.mark.asyncio
async def test_read_file_forwards_video_when_model_supports_video(tmp_path: pathlib.Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    vid_path = tmp_path / "clip.mp4"
    vid_path.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64)

    seen_videos: list[list[str]] = []
    step = {"n": 0}

    def responder(msgs, tools):  # type: ignore[no-untyped-def]
        step["n"] += 1
        for m in msgs:
            if m.videos:
                seen_videos.append(list(m.videos))
        if step["n"] == 1:
            return ModelResponse(
                content="",
                tool_calls=[ToolCall(id="call_vid_1", name="read_file", arguments={"path": str(vid_path)})],
                usage=Usage(input_tokens=10, output_tokens=5),
            )
        return ModelResponse(content="Watched clip.mp4 directly.", usage=Usage(input_tokens=20, output_tokens=6))

    rt = Runtime(
        storage=tmp_path / "storage",
        workspace_root=tmp_path,
        enable_coding_tools=True,
        enable_web_tools=False,
        enable_delegation=False,
    )
    monkeypatch.setattr(rt, "model_supports_video", lambda _spec: True)

    agent = Agent(id="video_test", model=MockProvider(responder=responder), instructions="Inspect files.")
    res = await rt.run(agent, "Watch clip.mp4.", session_id="sess_vid_direct")

    assert res.output == "Watched clip.mp4 directly."
    assert len(seen_videos) == 1
    assert seen_videos[0][0].startswith("data:video/mp4;base64,")


@pytest.mark.asyncio
async def test_read_file_video_fallback_reminder_when_unsupported(tmp_path: pathlib.Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    vid_path = tmp_path / "clip.mp4"
    vid_path.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64)

    seen_prompts: list[str] = []
    step = {"n": 0}

    def responder(msgs, tools):  # type: ignore[no-untyped-def]
        step["n"] += 1
        for m in msgs:
            if m.videos:
                raise AssertionError("videos should not be forwarded to non-video model")
            if m.role == Role.USER and m.content:
                seen_prompts.append(m.content)
        if step["n"] == 1:
            return ModelResponse(
                content="",
                tool_calls=[ToolCall(id="call_vid_2", name="read_file", arguments={"path": str(vid_path)})],
                usage=Usage(input_tokens=10, output_tokens=5),
            )
        return ModelResponse(content="Need contact sheet instead.", usage=Usage(input_tokens=20, output_tokens=6))

    rt = Runtime(
        storage=tmp_path / "storage",
        workspace_root=tmp_path,
        enable_coding_tools=True,
        enable_web_tools=False,
        enable_delegation=False,
    )
    monkeypatch.setattr(rt, "model_supports_video", lambda _spec: False)

    agent = Agent(id="video_fallback_test", model=MockProvider(responder=responder), instructions="Inspect files.")
    res = await rt.run(agent, "Watch clip.mp4.", session_id="sess_vid_fallback")

    assert res.output == "Need contact sheet instead."
    assert any("does not support direct video input" in p for p in seen_prompts)
