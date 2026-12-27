# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: tests/test_phase9.py - Tests/benchmark module (tests/test_phase9.py).

from __future__ import annotations

import pathlib
import struct
import urllib.error

import pytest

from harness import Agent, ImageInput, Runtime
from harness.core.credentials import resolve_credential
from harness.core.session_title import derive_fallback_title, generate_llm_title
from harness.core.types import Message, Role
from harness.perception.mirage import MiragePipeline, offload_oldest_images
from harness.providers.base import ModelResponse
from harness.providers.mock import MockProvider
from harness.providers.transports import _compute_backoff, _is_retryable


def _make_png(w: int = 16, h: int = 16) -> bytes:
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I", len(ihdr)) + b"IHDR" + ihdr + b"\x00\x00\x00\x00"


def test_credential_precedence(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
    proj = tmp_path / "proj"
    home = tmp_path / "home"
    proj.mkdir()
    home.mkdir()
    (proj / ".env").write_text("TEST_API_KEY=from-proj\n", encoding="utf-8")
    (home / ".env").write_text("TEST_API_KEY=from-home\nONLY_HOME=home-secret\n", encoding="utf-8")
    monkeypatch.delenv("TEST_API_KEY", raising=False)
    monkeypatch.delenv("ONLY_HOME", raising=False)

    assert resolve_credential("TEST_API_KEY", project_root=proj, user_home=home) == "from-proj"
    assert resolve_credential("ONLY_HOME", project_root=proj, user_home=home) == "home-secret"
    monkeypatch.setenv("TEST_API_KEY", "from-env")
    assert resolve_credential("TEST_API_KEY", project_root=proj, user_home=home) == "from-env"
    assert resolve_credential("TEST_API_KEY", explicit="from-arg", project_root=proj, user_home=home) == "from-arg"


@pytest.mark.asyncio
async def test_session_title_and_runtime_emission(tmp_path: pathlib.Path) -> None:
    assert derive_fallback_title("Fix the login redirect bug on mobile Safari please") == "Fix the login redirect bug"
    llm = MockProvider(responses=[ModelResponse(content="Mobile login redirect fix")])
    assert await generate_llm_title("Fix login redirect bug", llm) == "Mobile login redirect fix"

    rt = Runtime(storage=tmp_path / "rt9")
    events = []
    rt.event_bus.subscribe(lambda ev: events.append(ev))
    agent = Agent(id="t9", model=MockProvider(responses=[ModelResponse(content="a"), ModelResponse(content="b")]))
    await rt.run(agent, "Build a fast cache layer", session_id="s_title")
    await rt.run(agent, "Follow up question", session_id="s_title")
    titles = [e for e in events if e.type == "session.title"]
    assert len(titles) == 1
    assert titles[0].data["title"] == "Build a fast cache layer"
    rt.close()


def test_retry_policy_helpers() -> None:
    err_429 = urllib.error.HTTPError("http://x", 429, "Too Many Requests", {}, None)  # type: ignore[arg-type]
    err_400 = urllib.error.HTTPError("http://x", 400, "Bad Request", {}, None)  # type: ignore[arg-type]
    assert _is_retryable(err_429) is True
    assert _is_retryable(err_400) is False
    assert _is_retryable(TimeoutError()) is True
    assert _compute_backoff(0, retry_after=2.5, max_delay=10.0) == 2.5
    d = _compute_backoff(1, initial_delay=0.5, max_delay=10.0, jitter_ratio=0.0)
    assert d == 1.0


@pytest.mark.asyncio
async def test_image_offload_and_stream_error_handling() -> None:
    img1 = ImageInput(data=_make_png(10, 10)).to_data_url()
    img2 = ImageInput(data=_make_png(20, 20)).to_data_url()
    msgs = [
        Message(role=Role.USER, content="first", images=[img1]),
        Message(role=Role.USER, content="second", images=[img2]),
    ]
    mirage = MiragePipeline(processor=lambda d, m, i: f"cached:{i}")
    offloaded = await offload_oldest_images(msgs, mirage, keep_latest=1)
    assert offloaded == 1
    assert msgs[0].images == []
    assert "<visual_artifact" in msgs[0].content
    assert len(msgs[1].images) == 1
    mirage.close()

    # Runtime.stream() emits clean error + run.end instead of crashing silently
    def boom(data, mime, image_id):
        raise RuntimeError("vision service 503")

    rt = Runtime(mirage_enabled=True, mirage_processor=boom)
    agent = Agent(id="err-a", model=MockProvider())
    seen = []
    async for ev in rt.stream(agent, "inspect", images=[ImageInput(data=_make_png())]):
        seen.append(ev.type)
    assert "error" in seen
    assert seen[-1] == "run.end"
    rt.close()
