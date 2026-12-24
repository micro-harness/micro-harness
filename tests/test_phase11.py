# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: tests/test_phase11.py - Tests/benchmark module (tests/test_phase11.py).

from __future__ import annotations

import asyncio
import json
import pathlib

import pytest

from harness import Agent, Runtime
from harness.providers.base import ModelResponse
from harness.providers.mock import MockProvider
from harness.streaming import SSEServer
from harness.tools.mcp import list_mcp_resources, read_mcp_resource
from harness.tools.web import html_to_text, make_web_search_tool, validate_public_url


def test_ssrf_guard_and_html_to_text() -> None:
    out = html_to_text("<html><script>alert(1)</script><body><h1>Hello</h1><p>World</p></body></html>")
    assert out == "# Hello\n\nWorld"
    assert "alert" not in out

    for bad in ("file:///etc/passwd", "http://127.0.0.1:8080/", "http://localhost/admin", "http://169.254.169.254/latest", "http://10.0.0.1/"):
        with pytest.raises(ValueError, match="SSRF_BLOCKED"):
            validate_public_url(bad)


@pytest.mark.asyncio
async def test_web_search_and_mcp_resources() -> None:
    spec = make_web_search_tool(lambda q, n: [{"title": f"Hit {q}", "url": "https://example.com"}])
    out = await spec.fn(query="rust", max_results=2)
    assert "Hit rust" in out

    class FakeMCP:
        async def list_resources(self):
            return [{"uri": "mem://readme", "name": "README", "mimeType": "text/plain"}]

        async def read_resource(self, uri: str):
            return f"body-of-{uri}"

    res_list = await list_mcp_resources(FakeMCP())
    assert res_list == [{"uri": "mem://readme", "name": "README", "mimeType": "text/plain"}]
    body = await read_mcp_resource(FakeMCP(), "mem://readme")
    assert body == "body-of-mem://readme"


@pytest.mark.asyncio
async def test_cross_session_fts5_search_and_http_endpoint(tmp_path: pathlib.Path) -> None:
    rt = Runtime(storage=tmp_path / "p11_rt")
    a = Agent(id="a11", model=MockProvider(responses=[ModelResponse(content="Using DuckDB for analytics."), ModelResponse(content="Using Postgres for OLTP.")]))
    await rt.run(a, "What analytics DB?", session_id="s_duck")
    await rt.run(a, "What OLTP DB?", session_id="s_pg")

    hits = rt.memory.search_sessions("DuckDB analytics")
    assert hits and hits[0]["session_id"] == "s_duck"

    srv = SSEServer(rt, port=0, default_agent=a)
    host, port = await srv.start()
    try:
        reader, writer = await asyncio.open_connection(host, port)
        req = f"GET /sessions/search?q=Postgres HTTP/1.1\r\nHost: {host}:{port}\r\nConnection: close\r\n\r\n".encode("ascii")
        writer.write(req)
        await writer.drain()
        raw = await asyncio.wait_for(reader.read(), timeout=5.0)
        writer.close()
        await writer.wait_closed()
        _, payload = raw.decode("utf-8").split("\r\n\r\n", 1)
        data = json.loads(payload)
        assert data["hits"] and data["hits"][0]["session_id"] == "s_pg"
    finally:
        await srv.stop()
        rt.close()
