# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: tests/test_providers_and_sse.py - Tests/benchmark module (tests/test_providers_and_sse.py).

from __future__ import annotations

import asyncio
import json

import pytest

from harness import Agent, Runtime, get_provider, list_providers
from harness.providers.base import ModelResponse
from harness.providers.catalog import parse_model_spec, provider_count
from harness.providers.mock import MockProvider
from harness.providers.transports import _parse_openai_sse_lines
from harness.streaming import SSEServer, parse_sse_block


def test_evan_provider_catalog_200_plus() -> None:
    count = provider_count()
    assert count >= 200, f"Expected 200+ built-in providers in catalog, got {count}"
    ids = list_providers()
    assert "openai" in ids
    assert "anthropic" in ids
    assert "google" in ids
    assert "deepseek" in ids

    groq = get_provider("groq")
    assert groq is not None
    assert "api.groq.com" in groq.base_url
    assert parse_model_spec("claude-sonnet-4") == ("anthropic", "claude-sonnet-4")
    assert parse_model_spec("groq:llama-3.3-70b") == ("groq", "llama-3.3-70b")


def test_openai_sse_chunk_parser() -> None:
    lines = [
        'data: {"choices":[{"delta":{"role":"assistant","content":"Hello "},"finish_reason":null}]}',
        'data: {"choices":[{"delta":{"content":"world"},"finish_reason":null}]}',
        'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"call_1","function":{"name":"ping","arguments":"{\\"a\\":"}}]},"finish_reason":null}]}',
        'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"function":{"arguments":"1}"}}]},"finish_reason":"tool_calls"}]}',
        'data: {"usage":{"prompt_tokens":10,"completion_tokens":5}}',
        "data: [DONE]",
    ]
    chunks = _parse_openai_sse_lines(lines)
    assert "".join(c.delta for c in chunks) == "Hello world"
    tcs = [tc for c in chunks for tc in c.tool_calls]
    assert len(tcs) == 1
    assert tcs[0].name == "ping"
    assert tcs[0].arguments == {"a": 1}
    usages = [c.usage for c in chunks if c.usage]
    assert usages and usages[-1].total_tokens == 15


@pytest.mark.asyncio
async def test_sse_server_stream_and_replay() -> None:
    rt = Runtime()
    agent = Agent(
        id="streamer",
        model=MockProvider(responses=[ModelResponse(content="Hello SSE streaming world!")]),
    )
    server = SSEServer(rt, port=0, default_agent=agent)
    host, port = await server.start()
    try:
        reader, writer = await asyncio.open_connection(host, port)
        body = json.dumps({"prompt": "hi", "run_id": "run_sse_1"}).encode("utf-8")
        req = (
            f"POST /runs/stream HTTP/1.1\r\n"
            f"Host: {host}:{port}\r\n"
            f"Content-Type: application/json\r\n"
            f"Content-Length: {len(body)}\r\n"
            "Connection: close\r\n\r\n"
        ).encode("ascii") + body
        writer.write(req)
        await writer.drain()

        raw = await asyncio.wait_for(reader.read(), timeout=5.0)
        writer.close()
        await writer.wait_closed()

        text = raw.decode("utf-8")
        assert "text/event-stream" in text
        _, body_part = text.split("\r\n\r\n", 1)
        blocks = [b for b in body_part.split("\n\n") if b.strip()]
        parsed = [p for b in blocks if (p := parse_sse_block(b)) is not None]
        event_names = [p["event"] for p in parsed]

        assert "run.start" in event_names
        assert "token.delta" in event_names
        assert "run.end" in event_names
        # Monotonic IDs
        ids = [p["id"] for p in parsed if p["id"] is not None]
        assert ids == sorted(ids) and len(ids) == len(set(ids))
        # Replay since first ID returns strictly subsequent events
        replayed = rt.event_bus.replay_since(ids[0])
        assert all(ev.seq > ids[0] for ev in replayed)
    finally:
        await server.stop()
        rt.close()
