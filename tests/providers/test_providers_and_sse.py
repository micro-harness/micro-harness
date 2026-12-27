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


@pytest.mark.asyncio
async def test_providers_dashboard_oauth_custom_and_dotenv_apply(tmp_path: pathlib.Path) -> None:
    import json
    import urllib.request
    from harness.providers.oauth import CustomProviderStore, OAuthProviderManager, upsert_dotenv_values

    # 1. Safe comment-preserving .env upsert
    env_file = tmp_path / ".env"
    env_file.write_text("# Keep comment\nEXISTING=1\nGROQ_API_KEY=old\n", encoding="utf-8")
    applied = upsert_dotenv_values(env_file, {"GROQ_API_KEY": "new_key", "ADDED_KEY": "val2"})
    assert set(applied) == {"GROQ_API_KEY", "ADDED_KEY"}
    txt = env_file.read_text(encoding="utf-8")
    assert "# Keep comment" in txt and "EXISTING=1" in txt and "GROQ_API_KEY=new_key" in txt and "ADDED_KEY=val2" in txt

    # 2. CustomProviderStore upsert + delete
    cstore = CustomProviderStore(tmp_path / "st")
    rec = cstore.upsert(provider_id="", name="Ollama Local", base_url="http://127.0.0.1:11434/v1", models=["llama3"])
    assert rec["id"] == "ollama-local"
    assert len(cstore.list()) == 1
    assert cstore.delete("ollama-local") is True

    # 3. OAuthProviderManager initial state + disconnect
    omgr = OAuthProviderManager(tmp_path / "st")
    olist = omgr.list_providers()
    assert {p["id"] for p in olist} == {"github_copilot", "openai_chatgpt"}

    # 4. Live SSEServer /providers/dashboard + /providers/apply + /providers/custom
    rt = Runtime(storage=tmp_path / "rt", workspace_root=tmp_path)
    server = SSEServer(rt, host="127.0.0.1", port=0)
    host, port = await server.start()
    try:
        def _req(method: str, path: str, body: dict | None = None) -> dict:
            data = json.dumps(body).encode("utf-8") if body is not None else None
            req = urllib.request.Request(
                f"http://{host}:{port}{path}",
                data=data,
                headers={"Content-Type": "application/json"} if data else {},
                method=method,
            )
            with urllib.request.urlopen(req, timeout=5) as resp:
                return json.loads(resp.read().decode("utf-8"))

        dash = await asyncio.to_thread(_req, "GET", "/providers/dashboard")
        assert len(dash["oauth"]) == 2
        assert len(dash["cloud"]) >= 200

        ap = await asyncio.to_thread(_req, "POST", "/providers/apply", {"env_updates": {"TEST_CUSTOM_KEY": "abc123"}})
        assert ap["ok"] is True and "TEST_CUSTOM_KEY" in ap["applied_keys"]

        cp = await asyncio.to_thread(
            _req,
            "POST",
            "/providers/custom",
            {"name": "Local vLLM", "base_url": "http://127.0.0.1:8000/v1", "models": ["qwen-local"]},
        )
        assert cp["ok"] is True and cp["provider"]["id"] == "local-vllm"

        # Workspace file explorer endpoints: create -> tree -> search -> read -> write -> traversal block
        cr = await asyncio.to_thread(
            _req,
            "POST",
            "/files/create",
            {"path": "notes/demo.md", "is_dir": False, "content": "# Hello\nInitial body\n"},
        )
        assert cr["ok"] is True and cr["path"] == "notes/demo.md"

        tree = await asyncio.to_thread(_req, "GET", "/files/tree")
        assert any(e["name"] == "notes" and e["is_dir"] for e in tree["entries"])

        hits = await asyncio.to_thread(_req, "GET", "/files/tree?q=demo")
        assert any(e["path"] == "notes/demo.md" for e in hits["entries"])

        rd = await asyncio.to_thread(_req, "GET", "/files/read?path=notes/demo.md")
        assert rd["content"] == "# Hello\nInitial body\n" and rd["is_binary"] is False

        wr = await asyncio.to_thread(
            _req,
            "POST",
            "/files/write",
            {"path": "notes/demo.md", "content": "# Updated\nEdited line\n"},
        )
        assert wr["ok"] is True and wr["line_count"] == 3

        rd2 = await asyncio.to_thread(_req, "GET", "/files/read?path=notes/demo.md")
        assert "Edited line" in rd2["content"]

        # Path traversal must be rejected with 403
        def _req_status(path: str) -> int:
            try:
                with urllib.request.urlopen(f"http://{host}:{port}{path}", timeout=5) as resp:
                    return resp.status
            except urllib.error.HTTPError as err:
                return err.code

        assert await asyncio.to_thread(_req_status, "/files/read?path=../../etc/passwd") == 403

        # Localhost Origin/Host security guard must reject cross-origin requests with 403
        def _req_with_headers(path: str, extra_headers: dict[str, str]) -> tuple[int, str | None]:
            req = urllib.request.Request(f"http://{host}:{port}{path}", headers=extra_headers)
            try:
                with urllib.request.urlopen(req, timeout=5) as resp:
                    return resp.status, resp.headers.get("Access-Control-Allow-Origin")
            except urllib.error.HTTPError as err:
                return err.code, err.headers.get("Access-Control-Allow-Origin")

        assert (await asyncio.to_thread(_req_with_headers, "/health", {"Origin": "https://evil.example"}))[0] == 403
        local_origin = f"http://localhost:{port}"
        assert await asyncio.to_thread(_req_with_headers, "/health", {"Origin": local_origin}) == (200, local_origin)
        assert (await asyncio.to_thread(_req_with_headers, "/health", {"Host": "evil.example:8765"}))[0] == 403
    finally:
        await server.stop()
        rt.close()


def test_per_model_supported_efforts() -> None:
    from harness.providers.transports import record_model_efforts, resolve_model_efforts

    # Vendor name "thinkingmachines" must NOT falsely trigger max/xhigh
    effs, dflt = resolve_model_efforts("nvidia:thinkingmachines/inkling-2-mini")
    assert effs == ("off", "low", "medium", "high") and dflt == "medium"

    # Non-reasoning models report only ("off",)
    assert resolve_model_efforts("openai:gpt-4o") == (("off",), "off")
    assert resolve_model_efforts("nvidia:mistralai/mistral-large-4-1t-a52b") == (("off",), "off")
    assert resolve_model_efforts("groq:llama-3.3-70b-versatile") == (("off",), "off")

    # Extended reasoning tiers
    assert resolve_model_efforts("anthropic:claude-opus-4-6") == (("off", "low", "medium", "high", "xhigh", "max"), "high")
    assert resolve_model_efforts("nvidia:nvidia/nemotron-3.5-super-vl-120b-a12b") == (("off", "low", "medium", "high", "xhigh", "max"), "high")
    assert resolve_model_efforts("openai_chatgpt:gpt-6-luna") == (("low", "medium", "high", "xhigh"), "high")
    assert resolve_model_efforts("openai:o3") == (("low", "medium", "high"), "medium")
    assert resolve_model_efforts("google:gemini-2.5-pro") == (("low", "medium", "high", "max"), "high")

    # Live provider-reported levels take top precedence
    record_model_efforts("openai_chatgpt", "custom-codex-test", ["low", "high"], "low")
    assert resolve_model_efforts("openai_chatgpt:custom-codex-test") == (("low", "high"), "low")


@pytest.mark.asyncio
async def test_sse_server_serves_bundled_web_ui(tmp_path) -> None:
    import urllib.error
    import urllib.request

    dist = tmp_path / "web_dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html><html><body>microharness-ui</body></html>", encoding="utf-8")
    (dist / "assets" / "app-abc123.js").write_text("console.log('mh');", encoding="utf-8")

    rt = Runtime(storage=tmp_path / "data")
    server = SSEServer(rt, host="127.0.0.1", port=0, web_dist=dist)
    host, port = await server.start()
    try:
        def _fetch(method: str, path: str) -> tuple[int, dict[str, str], bytes]:
            req = urllib.request.Request(f"http://{host}:{port}{path}", method=method)
            try:
                with urllib.request.urlopen(req, timeout=5) as resp:
                    return resp.status, {k.lower(): v for k, v in resp.headers.items()}, resp.read()
            except urllib.error.HTTPError as err:
                return err.code, {k.lower(): v for k, v in err.headers.items()}, err.read()

        st, hdrs, body = await asyncio.to_thread(_fetch, "GET", "/")
        assert st == 200
        assert "text/html" in hdrs.get("content-type", "")
        assert b"microharness-ui" in body

        st_a, hdrs_a, body_a = await asyncio.to_thread(_fetch, "GET", "/assets/app-abc123.js")
        assert st_a == 200
        assert "javascript" in hdrs_a.get("content-type", "")
        assert "immutable" in hdrs_a.get("cache-control", "")
        assert body_a == b"console.log('mh');"

        # SPA client route fallback
        st_spa, _, body_spa = await asyncio.to_thread(_fetch, "GET", "/chat/demo")
        assert st_spa == 200 and b"microharness-ui" in body_spa

        # Unknown API route stays 404 (must not return index.html)
        st_api, _, _ = await asyncio.to_thread(_fetch, "GET", "/api/does-not-exist")
        assert st_api == 404

        # HEAD returns headers with empty body
        st_head, hdrs_head, body_head = await asyncio.to_thread(_fetch, "HEAD", "/")
        assert st_head == 200 and int(hdrs_head.get("content-length", "0")) > 0 and body_head == b""
    finally:
        await server.stop()
        rt.close()


@pytest.mark.asyncio
async def test_update_status_route_and_semver(tmp_path, monkeypatch) -> None:
    import urllib.request
    from harness.streaming.routes import update as update_mod

    assert update_mod.is_newer_version("0.4.3", "0.4.2") is True
    assert update_mod.is_newer_version("0.10.0", "0.4.2") is True
    assert update_mod.is_newer_version("0.4.2", "0.4.2") is False
    assert update_mod.is_newer_version("0.4.1", "0.4.2") is False

    update_mod._STATUS_CACHE = None
    monkeypatch.setattr(
        update_mod,
        "fetch_latest_pypi_version",
        lambda timeout=4.0: ("9.9.9", "https://pypi.org/project/zeroharness/9.9.9/", ""),
    )

    rt = Runtime(storage=tmp_path / "data")
    server = SSEServer(rt, host="127.0.0.1", port=0)
    host, port = await server.start()
    try:
        def _get(path: str) -> dict:
            with urllib.request.urlopen(f"http://{host}:{port}{path}", timeout=5) as resp:
                return json.loads(resp.read().decode("utf-8"))

        st = await asyncio.to_thread(_get, "/update/status?force=1")
        assert st["latest_version"] == "9.9.9"
        assert st["update_available"] is True

        hlth = await asyncio.to_thread(_get, "/health")
        assert hlth["ok"] is True and isinstance(hlth.get("version"), str)
    finally:
        update_mod._STATUS_CACHE = None
        await server.stop()
        rt.close()


@pytest.mark.asyncio
async def test_grounded_away_summary_recap() -> None:
    from harness.core.types import Message, Role, ToolCall
    from harness.providers.base import ModelChunk
    from harness.services.recap import NO_TASK_RECAP, generate_away_summary

    captured: list[list[Message]] = []

    class CaptureModel:
        async def stream(self, messages, *, tools=None, max_tokens=None, temperature=None, reasoning_effort=None):
            captured.append(list(messages))
            yield ModelChunk(delta=f"※ recap: {NO_TASK_RECAP}", finish_reason="stop")

    model = CaptureModel()

    # 1) Unanswered user turn (e.g. after 401 error) must return None without calling LLM
    res_unanswered = await generate_away_summary(model, [Message(role=Role.USER, content="hi")])
    assert res_unanswered is None and len(captured) == 0

    # 2) Completed turn passes anti-hallucination system prompt, tool digest, session memory, and strips echoed prefix
    msgs = [
        Message(role=Role.USER, content="fix server.py"),
        Message(
            role=Role.ASSISTANT,
            content="Checking server.py",
            tool_calls=[ToolCall(id="c1", name="read_file", arguments={"path": "src/server.py"})],
        ),
    ]
    res = await generate_away_summary(model, msgs, memory="# Current State\nFixing CORS in server.py")
    assert res == NO_TASK_RECAP
    assert len(captured) == 1
    sent = captured[0]
    assert sent[0].role == Role.SYSTEM and "NEVER invent" in sent[0].content
    assert any("[tools: read_file(src/server.py)]" in (m.content or "") for m in sent)
    assert "Fixing CORS in server.py" in sent[-1].content


@pytest.mark.asyncio
async def test_settings_api_key_persists_to_storage_dotenv(tmp_path, monkeypatch) -> None:
    import urllib.request

    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    storage = tmp_path / "zh_home"
    rt = Runtime(storage=storage)
    server = SSEServer(rt, host="127.0.0.1", port=0)
    host, port = await server.start()
    try:
        def _post(path: str, payload: dict) -> dict:
            req = urllib.request.Request(
                f"http://{host}:{port}{path}",
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=5) as resp:
                return json.loads(resp.read().decode("utf-8"))

        res = await asyncio.to_thread(_post, "/settings", {"provider": "groq", "api_key": "gsk_test_persist_123"})
        assert res["ok"] is True
        env_file = storage / ".env"
        assert env_file.is_file()
        assert "GROQ_API_KEY=gsk_test_persist_123" in env_file.read_text(encoding="utf-8")
    finally:
        monkeypatch.delenv("GROQ_API_KEY", raising=False)
        await server.stop()
        rt.close()



