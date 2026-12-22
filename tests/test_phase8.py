# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: tests/test_phase8.py - Tests/benchmark module (tests/test_phase8.py).

from __future__ import annotations

import asyncio
import json
import pathlib

import pytest

from harness import Agent, Runtime
from harness.providers.base import ModelResponse
from harness.providers.mock import MockProvider
from harness.streaming import SSEServer


async def _http_req(host: str, port: int, method: str, path: str, body: dict | None = None) -> tuple[str, dict]:
    reader, writer = await asyncio.open_connection(host, port)
    raw_body = json.dumps(body).encode("utf-8") if body is not None else b""
    req = (
        f"{method} {path} HTTP/1.1\r\n"
        f"Host: {host}:{port}\r\n"
        "Content-Type: application/json\r\n"
        f"Content-Length: {len(raw_body)}\r\n"
        "Connection: close\r\n\r\n"
    ).encode("ascii") + raw_body
    writer.write(req)
    await writer.drain()
    raw = await asyncio.wait_for(reader.read(), timeout=5.0)
    writer.close()
    await writer.wait_closed()
    head, payload = raw.decode("utf-8").split("\r\n\r\n", 1)
    status = head.splitlines()[0]
    return status, json.loads(payload)


@pytest.mark.asyncio
async def test_sse_server_rest_endpoints(tmp_path: pathlib.Path) -> None:
    rt = Runtime(storage=tmp_path / "api_rt")
    agent = Agent(id="api-agent", model=MockProvider(responses=[ModelResponse(content="pong")]))
    await rt.run(agent, "ping", session_id="s_api")

    srv = SSEServer(rt, port=0, default_agent=agent)
    host, port = await srv.start()
    try:
        st, presets = await _http_req(host, port, "GET", "/presets")
        assert "200" in st and len(presets["presets"]) == 3

        st, provs = await _http_req(host, port, "GET", "/providers?q=nvidia")
        assert "200" in st and provs["total"] >= 200 and "nvidia" in provs["providers"]

        st, sess = await _http_req(host, port, "GET", "/sessions")
        assert "200" in st and any(s["session_id"] == "s_api" for s in sess["sessions"])

        st, pol = await _http_req(host, port, "POST", "/sessions/s_api/permission", {"mode": "read-only"})
        assert "200" in st and pol["permission"]["mode"] == "read-only"

        st, hist = await _http_req(host, port, "GET", "/sessions/s_api/history")
        assert "200" in st and len(hist["messages"]) == 2
        assert hist["permission"]["mode"] == "read-only"
    finally:
        await srv.stop()
        rt.close()
