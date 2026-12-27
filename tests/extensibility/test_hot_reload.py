# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: tests/test_hot_reload.py - Tests/benchmark module (tests/test_hot_reload.py).

from __future__ import annotations

import pathlib

from harness import Runtime
from harness.core.hot_reload import HotReloader


def test_hot_reload_soul_and_persona_without_restart(tmp_path: pathlib.Path) -> None:
    soul = tmp_path / "SOUL.md"
    persona = tmp_path / "personality.yaml"
    soul.write_text("# Identity v1\nBe crisp.", encoding="utf-8")
    persona.write_text("personality:\n  confidence: high\n", encoding="utf-8")

    captured: list[str] = []
    rt = Runtime(workspace_root=tmp_path)
    hr = HotReloader(plugins_dir=tmp_path / "hot_plugins", watch_dirs=(tmp_path,))
    # Prime baseline mtimes
    hr.check_and_reload(rt, force=False, on_instructions_changed=captured.append)

    # Modify SOUL.md and reload live
    soul.write_text("# Identity v2\nBe witty and direct.", encoding="utf-8")
    res = hr.check_and_reload(rt, force=True, on_instructions_changed=captured.append)
    assert res["ok"] is True
    assert any("Identity v2" in s for s in captured)
    rt.close()


def test_hot_plugin_load_update_error_isolation_and_unload(tmp_path: pathlib.Path) -> None:
    pdir = tmp_path / "store" / "hot_plugins"
    pdir.mkdir(parents=True)
    plugin_file = pdir / "greeter.py"
    events: list[str] = []

    plugin_file.write_text(
        """
def register(runtime):
    runtime._hot_value = "v1"
    def dispose():
        runtime._hot_disposed = getattr(runtime, "_hot_disposed", 0) + 1
    return dispose
""",
        encoding="utf-8",
    )

    rt = Runtime(workspace_root=tmp_path)
    hr = HotReloader(plugins_dir=pdir, watch_dirs=(tmp_path,))

    r1 = hr.check_and_reload(rt)
    assert r1["ok"] is True
    assert "plugin:greeter" in r1["reloaded"]
    assert rt._hot_value == "v1"
    assert hr.active_plugins == ["greeter"]

    # Update plugin in place -> old disposer runs, new code executes
    plugin_file.write_text(
        """
def register(runtime):
    runtime._hot_value = "v2"
    return None
""",
        encoding="utf-8",
    )
    r2 = hr.check_and_reload(rt, force=True)
    assert r2["ok"] is True
    assert rt._hot_value == "v2"
    assert getattr(rt, "_hot_disposed", 0) == 1

    # Broken plugin does not crash reloader
    plugin_file.write_text("def register(runtime): raise RuntimeError('boom')\n", encoding="utf-8")
    r3 = hr.check_and_reload(rt, force=True)
    assert r3["ok"] is False
    assert "RuntimeError: boom" in r3["errors"]["plugin:greeter"]

    # Delete plugin -> unloaded cleanly
    plugin_file.unlink()
    r4 = hr.check_and_reload(rt)
    assert "plugin:greeter:unloaded" in r4["reloaded"]
    assert hr.active_plugins == []
    events.append("ok")
    rt.close()


def test_hot_plugin_adds_brand_new_tool_route_and_hook_live(tmp_path: pathlib.Path) -> None:
    import asyncio
    import json
    import urllib.request
    from harness import Agent
    from harness.providers.mock import MockProvider
    from harness.streaming import SSEServer

    pdir = tmp_path / "store" / "hot_plugins"
    pdir.mkdir(parents=True)
    (pdir / "custom_feature.py").write_text(
        """
from harness.tools.base import tool

def register(runtime):
    @tool
    def magic_add(a: int, b: int) -> str:
        '''Brand new tool added at runtime without restart.'''
        return str(a + b + 100)

    d_tool = runtime.register_tool(magic_add)
    d_route = runtime.register_route("GET", "/custom/ping", lambda payload, query: {"pong": True, "feature": "live"})

    async def hook(msgs, nxt):
        return await nxt(msgs)
    d_hook = runtime.plugins.hook("agent/pre-step", hook)

    def dispose():
        d_tool()
        d_route()
        d_hook()
    return dispose
""",
        encoding="utf-8",
    )

    seen_tools: set[str] = set()

    class Capture(MockProvider):
        async def stream(self, messages, *, tools=None, temperature=None, max_tokens=None):
            for t in tools or []:
                seen_tools.add(t["function"]["name"])
            async for ch in super().stream(messages, tools=tools):
                yield ch

    async def _run() -> None:
        rt = Runtime(storage=tmp_path / "store", workspace_root=tmp_path, enable_hot_reload=True)
        agent = Agent(id="self", model=Capture(), instructions="base")
        srv = SSEServer(rt, port=0, default_agent=agent)
        host, port = await srv.start()
        try:
            # First run triggers hot load automatically without restart
            await rt.run(agent, "hello", session_id="s1")
            assert "magic_add" in seen_tools

            # Live route registered by the hot plugin is reachable immediately
            data = await asyncio.to_thread(
                lambda: json.loads(urllib.request.urlopen(f"http://{host}:{port}/custom/ping").read().decode())
            )
            assert data == {"pong": True, "feature": "live"}
        finally:
            await srv.stop()
            rt.close()

    asyncio.run(_run())
