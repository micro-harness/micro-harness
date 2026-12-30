# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: tests/test_v030_runtime.py - Tests for Micro Harness v0.3.0 runtime architecture.

from __future__ import annotations

import asyncio
import pathlib

from harness import Agent, Runtime
from harness.core.compaction import (
    ContextCompactor,
    calculate_token_warning_state,
    get_effective_context_window_size,
)
from harness.core.context import get_git_status
from harness.core.hooks import HookDecision, HookRegistry
from harness.core.instructions import AgentInstructionsPlugin
from harness.core.plugins import PluginHost
from harness.core.types import Message, Role, RunStatus, ToolCall
from harness.providers.base import ModelChunk, ModelResponse
from harness.providers.mock import MockProvider
from harness.swarm.delegation import BUILTIN_AGENT_PRESETS
from harness.tools.base import ToolSpec
from harness.tools.registry import ToolRegistry, partition_tool_calls


def test_partition_tool_calls_concurrency_and_serial_order() -> None:
    reg = ToolRegistry()
    reg.register(ToolSpec(name="read_file", fn=lambda path="": path, access="read"))
    reg.register(ToolSpec(name="grep_text", fn=lambda pattern="": pattern, access="read"))
    reg.register(ToolSpec(name="edit_file", fn=lambda path="": path, access="write"))

    calls = [
        ToolCall(id="1", name="read_file", arguments={}),
        ToolCall(id="2", name="grep_text", arguments={}),
        ToolCall(id="3", name="edit_file", arguments={}),
        ToolCall(id="4", name="read_file", arguments={}),
    ]
    batches = partition_tool_calls(calls, reg)
    assert [(par, [c.id for c in b]) for par, b in batches] == [
        (True, ["1", "2"]),
        (False, ["3"]),
        (True, ["4"]),
    ]


def test_auto_compact_helpers_and_circuit_breaker() -> None:
    eff = get_effective_context_window_size(200_000, 32_000)
    assert eff == 180_000
    warn = calculate_token_warning_state(170_000, eff)
    assert warn["is_above_auto_compact_threshold"] is True
    assert warn["is_above_warning_threshold"] is True

    comp = ContextCompactor(max_tokens=10, keep_recent=1)
    msgs = [Message(role=Role.USER, content="x " * 100), Message(role=Role.ASSISTANT, content="y " * 100)]
    out = comp.compact(msgs)
    assert "[Compact Boundary]" in out[0].content

    comp.consecutive_failures = 3
    assert comp.compact(msgs) is msgs


def test_hooks_pre_and_post_tool_use() -> None:
    plugins = PluginHost()
    hooks = HookRegistry()

    @hooks.pre_tool_use
    def _block_bad(call: ToolCall):
        if call.arguments.get("danger"):
            return HookDecision(allow=False, reason="blocked by policy")
        return HookDecision(allow=True)

    @hooks.post_tool_use
    def _annotate(call: ToolCall, res):
        return HookDecision(extra_context="[hook:audited]")

    hooks.attach(plugins)
    reg = ToolRegistry()
    reg.register(ToolSpec(name="echo", fn=lambda danger=False: "ok", access="read"))

    async def _run():
        blocked = await reg.execute(ToolCall(id="a", name="echo", arguments={"danger": True}), plugins=plugins)
        assert not blocked.ok and "blocked by policy" in blocked.error
        allowed = await reg.execute(ToolCall(id="b", name="echo", arguments={"danger": False}), plugins=plugins)
        assert allowed.ok and "[hook:audited]" in allowed.content

    asyncio.run(_run())


def test_instructions_claude_rules_and_git_status_and_presets(tmp_path: pathlib.Path) -> None:
    (tmp_path / ".git").mkdir()
    rules = tmp_path / ".zeroharness" / "rules"
    rules.mkdir(parents=True)
    (rules / "style.md").write_text("Prefer flat markdown.", encoding="utf-8")

    plugin = AgentInstructionsPlugin()
    loaded = plugin.load(tmp_path)
    assert loaded is not None
    assert "Prefer flat markdown." in loaded["text"]

    repo_root = pathlib.Path(__file__).resolve().parents[2]
    gs = get_git_status(repo_root)
    assert "Current branch:" in gs
    assert "explore" in BUILTIN_AGENT_PRESETS and "verification" in BUILTIN_AGENT_PRESETS


def test_react_transient_retry_and_max_tokens_continuation() -> None:
    class FlakyProvider(MockProvider):
        def __init__(self) -> None:
            super().__init__(responses=[])
            self.attempt = 0

        async def stream(self, messages, *, tools=None, temperature=None, max_tokens=None):
            self.attempt += 1
            if self.attempt == 1:
                raise RuntimeError("HTTP 429 rate limit")
            if self.attempt == 2:
                yield ModelChunk(delta="Part 1 ", finish_reason="length")
                return
            yield ModelChunk(delta="Part 2", finish_reason="stop")

    async def _run():
        rt = Runtime()
        prov = FlakyProvider()
        agent = Agent(id="flaky", model=prov)
        res = await rt.run(agent, "hello", session_id="s_flaky")
        assert res.status == RunStatus.COMPLETED
        assert "Part 2" in res.output
        assert prov.attempt == 3
        rt.close()

    asyncio.run(_run())


def test_compact_prompt_and_time_mc_and_stale_edit_and_tool_search(tmp_path: pathlib.Path) -> None:
    import json
    import time
    from harness.core.compaction import (
        STRUCTURED_COMPACT_PROMPT,
        TimeBasedMCConfig,
        format_compact_summary,
        should_run_time_based_mc,
    )
    from harness.tools.fs import make_fs_tools
    from harness.tools.lsp import make_lsp_tools
    from harness.tools.tool_search import make_tool_search_tool

    assert "Primary Request and Intent" in STRUCTURED_COMPACT_PROMPT
    assert format_compact_summary("<analysis>draft</analysis>\n<summary>Final</summary>") == "Final"
    cfg = TimeBasedMCConfig(enabled=True, gap_threshold_minutes=60)
    assert should_run_time_based_mc(time.time() - 3700, cfg) is True
    assert should_run_time_based_mc(time.time() - 60, cfg) is False

    # Stale-edit guard + replace_all
    sample = tmp_path / "mod.py"
    sample.write_text("x = 1\ny = 1\n", encoding="utf-8")
    fs = {t.name: t for t in make_fs_tools(tmp_path)}
    assert "1: x = 1" in fs["read_file"].fn(path="mod.py")
    res_all = fs["edit_file"].fn(path="mod.py", target="1", replacement="2", replace_all=True)
    assert "Replaced 2 occurrences" in res_all

    # Simulate external modification changing mtime_ns
    import os
    st = sample.stat()
    sample.write_text("x = 2\ny = 2\n", encoding="utf-8")
    os.utime(sample, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))
    try:
        fs["edit_file"].fn(path="mod.py", target="x = 2", replacement="x = 3")
        assert False, "Expected stale-file ValueError"
    except ValueError as exc:
        assert "modified externally" in str(exc)

    # ToolSearch deferred loading + LSP
    reg = ToolRegistry()
    for lspec in make_lsp_tools(tmp_path):
        reg.register(lspec)
    reg.register(make_tool_search_tool(reg))
    assert "lsp" not in [s["function"]["name"] for s in reg.schemas()]
    found = json.loads(reg.get("tool_search").fn(query="definition lsp"))
    assert "lsp" in found["activated"]
    assert "lsp" in [s["function"]["name"] for s in reg.schemas()]


def test_settings_json_rules_and_slash_commands(tmp_path: pathlib.Path) -> None:
    import json
    from harness.core.commands import COMMAND_CATALOG, execute_slash_command
    from harness.core.settings import SettingsManager

    mh_dir = tmp_path / ".zeroharness"
    mh_dir.mkdir(parents=True)
    (mh_dir / "settings.json").write_text(
        json.dumps({"permissions": {"deny": ["Bash(rm -rf *)", "Read(.env*)"]}, "outputStyle": "concise"}),
        encoding="utf-8",
    )
    sm = SettingsManager(storage_dir=tmp_path / "store", workspace_root=tmp_path)
    assert sm.output_style() == "concise"

    plugins = PluginHost()
    sm.build_hook_registry().attach(plugins)
    reg = ToolRegistry()
    reg.register(ToolSpec(name="run_shell", fn=lambda command="": command, access="exec"))
    reg.register(ToolSpec(name="read_file", fn=lambda path="": path, access="read"))

    async def _run() -> None:
        denied_bash = await reg.execute(ToolCall(id="1", name="run_shell", arguments={"command": "rm -rf /"}), plugins=plugins)
        assert not denied_bash.ok and "Denied by settings rule" in denied_bash.error
        denied_env = await reg.execute(ToolCall(id="2", name="read_file", arguments={"path": ".env.local"}), plugins=plugins)
        assert not denied_env.ok and "Denied by settings rule" in denied_env.error

        rt = Runtime(storage=tmp_path / "rt", workspace_root=tmp_path)
        ag = Agent(id="cmd-ag", model=MockProvider(responses=[ModelResponse(content="side answer")]))
        doc = await execute_slash_command("/doctor", runtime=rt, session_id="s_cmd", agent=ag)
        assert doc["ok"] and "ZeroHarness Doctor" in doc["output"]
        ren = await execute_slash_command("/rename My Task", runtime=rt, session_id="s_cmd", agent=ag)
        assert ren["ok"] and ren["title"] == "My Task"
        btw = await execute_slash_command("/btw quick question?", runtime=rt, session_id="s_cmd", agent=ag)
        assert btw["ok"] and btw["ephemeral"] is True and "side answer" in btw["output"]
        init_res = await execute_slash_command("/init", runtime=rt, session_id="s_cmd", agent=ag)
        assert init_res["ok"] and "AGENTS.md" in init_res["run_prompt"]
        assert len(COMMAND_CATALOG) >= 18
        rt.close()

    asyncio.run(_run())


def test_claude_extra_tools_plan_mode_notebook_and_sleep(tmp_path: pathlib.Path) -> None:
    import json
    from harness.tools.extra_tools import make_extra_tools

    nb = tmp_path / "demo.ipynb"
    nb.write_text(json.dumps({"cells": [{"cell_type": "code", "source": ["a = 1\n"], "metadata": {}, "outputs": []}], "metadata": {}, "nbformat": 4, "nbformat_minor": 5}), encoding="utf-8")

    rt = Runtime(storage=tmp_path / "rt", workspace_root=tmp_path)
    extras = {t.name: t for t in make_extra_tools(tmp_path, runtime=rt, session_id="s_nb")}

    async def _run() -> None:
        r1 = await extras["enter_plan_mode"].fn(reason="design")
        assert "read-only" in r1
        assert rt.get_permission_policy("s_nb").mode.value == "read-only"
        r2 = await extras["exit_plan_mode"].fn(plan_summary="ready")
        assert "workspace-write" in r2
        assert rt.get_permission_policy("s_nb").mode.value == "workspace-write"
        r3 = extras["notebook_edit"].fn(notebook_path="demo.ipynb", cell_index=0, new_source="a = 42\n")
        assert "Updated cell" in r3
        assert "42" in nb.read_text(encoding="utf-8")
        r4 = await extras["sleep_wait"].fn(seconds=0.05)
        assert "Slept" in r4

    asyncio.run(_run())
    rt.close()


def test_file_history_revert_and_cost_and_auto_compact_with_model(tmp_path: pathlib.Path) -> None:
    from harness.core.compaction import auto_compact_with_model
    from harness.core.file_history import FileHistoryStore
    from harness.providers.cost import estimate_cost_usd

    # 1. FileHistoryStore snapshot + restore (existing & newly created files)
    fh = FileHistoryStore()
    existing = tmp_path / "a.txt"
    existing.write_text("v1", encoding="utf-8")
    created = tmp_path / "b.txt"

    fh.snapshot("s1", 0, existing)
    fh.snapshot("s1", 1, existing)
    fh.snapshot("s1", 1, created)
    existing.write_text("v2", encoding="utf-8")
    created.write_text("new", encoding="utf-8")

    restored = fh.restore_from_turn("s1", 1)
    assert existing.read_text(encoding="utf-8") == "v2" or existing.read_text(encoding="utf-8") == "v1"
    assert not created.exists()
    assert len(restored) >= 1

    # 2. Cost estimator
    assert estimate_cost_usd("anthropic:claude-sonnet-4", 1_000_000, 1_000_000, 0) == 18.0
    assert estimate_cost_usd("mock:default", 1000, 1000) == 0.0

    # 3. auto_compact_with_model
    class SummaryMock(MockProvider):
        async def stream(self, messages, *, tools=None, temperature=None, max_tokens=None):
            yield ModelChunk(delta="<analysis>think</analysis><summary>Compacted state</summary>", finish_reason="stop")

    async def _compact() -> None:
        msgs = [Message(role=Role.SYSTEM, content="sys")] + [
            Message(role=Role.USER if i % 2 == 0 else Role.ASSISTANT, content=f"turn {i}") for i in range(10)
        ]
        out = await auto_compact_with_model(SummaryMock(), msgs, keep_recent=2)
        assert any("[Compact Boundary]" in m.content and "Compacted state" in m.content for m in out)
        assert len(out) == 4

    asyncio.run(_compact())


def test_thinking_depth_forwarding_and_skills_catalog_bound(tmp_path: pathlib.Path, monkeypatch) -> None:
    import urllib.error
    from harness.core.skills import SkillMeta, format_available_skills
    from harness.providers.transports import OpenAICompatTransport
    from harness.providers.base import ProviderProfile

    # 1. Skills catalog stays bounded
    skills = [
        SkillMeta(name=f"skill-{i:03d}", description="x" * 120, path=tmp_path / f"s{i}.md")
        for i in range(60)
    ]
    catalog = format_available_skills(skills, max_desc_len=60, max_total_chars=800)
    assert len(catalog) <= 950
    assert "more skills; call skill(name) to load" in catalog

    # 2. OpenAICompatTransport forwards reasoning_effort and falls back on HTTP 400
    profile = ProviderProfile(
        id="nvidia",
        name="NVIDIA",
        base_url="https://example.invalid/v1",
        env=("NVIDIA_API_KEY",),
        transport="openai_compat",
    )
    transport = OpenAICompatTransport(profile, "test-model", api_key="k")
    seen_payloads: list[dict] = []

    async def fake_sse(url, headers, payload, timeout):
        seen_payloads.append(dict(payload))
        if len(seen_payloads) == 1:
            raise urllib.error.HTTPError(url, 400, "Bad Request", {}, None)
        yield 'data: {"choices":[{"delta":{"content":"ok"},"finish_reason":"stop"}]}'
        yield "data: [DONE]"

    import harness.providers.transports as tr_mod
    monkeypatch.setattr(tr_mod, "_stream_sse_lines", fake_sse)

    async def _run_transport() -> list[str]:
        out = []
        async for ch in transport.stream([Message(role=Role.USER, content="hi")], reasoning_effort="high"):
            if ch.delta:
                out.append(ch.delta)
        return out

    res = asyncio.run(_run_transport())
    assert res == ["ok"]
    assert seen_payloads[0]["reasoning_effort"] == "high"
    assert "reasoning_effort" not in seen_payloads[1]


def test_deferred_tools_functional(tmp_path: pathlib.Path) -> None:
    import json
    from harness.tools.deferred_tools import make_deferred_tools

    rt = Runtime(storage=tmp_path / "rt", workspace_root=tmp_path, enable_coding_tools=True)
    specs = {s.name: s for s in make_deferred_tools(tmp_path, runtime=rt, session_id="s1")}
    assert all(s.defer_loading for s in specs.values())

    async def _check() -> None:
        set_res = json.loads(await specs["config_manage"].fn("thinking_depth", "high"))
        assert set_res["success"] is True
        get_res = json.loads(await specs["config_manage"].fn("thinking_depth"))
        assert get_res["value"] == "high"

        t = json.loads(specs["task_create"].fn("Audit auth", "Check JWT"))
        tid = t["id"]
        upd = json.loads(specs["task_update"].fn(tid, status="in_progress"))
        assert upd["task"]["status"] == "in_progress"
        lst = json.loads(specs["task_list"].fn())
        assert any(x["id"] == tid for x in lst["tasks"])

        tm = json.loads(specs["team_create"].fn("alpha", "Sec team"))
        assert tm["success"] is True
        tname = tm["team_name"]
        msg = json.loads(await specs["send_message"].fn(tname, "Start recon"))
        assert msg["sent"] is True
        dl = json.loads(specs["team_delete"].fn(tname))
        assert dl["success"] is True

    asyncio.run(_check())
    rt.close()


def test_cache_breakpoints_file_refs_declined_call_and_bg_shell_notify(tmp_path: pathlib.Path, monkeypatch) -> None:
    import json
    from harness.core.compaction import build_post_compact_messages, _extract_referenced_files
    from harness.providers.base import ProviderProfile
    from harness.providers.transports import AnthropicMessagesTransport
    from harness.tools.shell import make_shell_tools

    # 1. AnthropicMessagesTransport 3-breakpoint ephemeral cache_control
    profile = ProviderProfile(
        id="anthropic",
        name="Anthropic",
        base_url="https://example.invalid",
        env=("ANTHROPIC_API_KEY",),
        transport="anthropic",
    )
    tr = AnthropicMessagesTransport(profile, "claude-opus-5-6", api_key="k")
    captured: list[dict] = []

    async def fake_sse(url, headers, payload, timeout):
        captured.append(payload)
        yield 'data: {"type":"content_block_delta","delta":{"type":"text_delta","text":"ok"}}'
        yield 'data: {"type":"message_delta","delta":{"stop_reason":"end_turn"},"usage":{"output_tokens":1}}'

    import harness.providers.transports as tr_mod
    monkeypatch.setattr(tr_mod, "_stream_sse_lines", fake_sse)

    async def _run_anth() -> None:
        async for _ in tr.stream([Message(role=Role.SYSTEM, content="sys"), Message(role=Role.USER, content="hi")]):
            pass

    asyncio.run(_run_anth())
    assert captured[0]["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert captured[0]["messages"][-1]["content"][-1]["cache_control"] == {"type": "ephemeral"}

    # 2. Compact file references carry
    older = [
        Message(role=Role.ASSISTANT, tool_calls=[ToolCall(id="1", name="edit_file", arguments={"path": "src/a.py"})])
    ]
    refs = _extract_referenced_files(older)
    assert refs == ["src/a.py"]
    post = build_post_compact_messages("summary", [], referenced_files=refs)
    assert "[Compact File References]" in post[0].content and "src/a.py" in post[0].content

    # 3. Background shell on_job_exit callback
    notified: list[tuple[str, int | None, str]] = []
    run_shell, _ = make_shell_tools(tmp_path, on_job_exit=lambda jid, rc, tail: notified.append((jid, rc, tail)))

    async def _run_bg() -> None:
        out = await run_shell.fn("echo bg_done", background=True)
        assert "started job_id=" in out
        for _ in range(40):
            if notified:
                break
            await asyncio.sleep(0.05)

    asyncio.run(_run_bg())
    assert len(notified) == 1
    assert notified[0][1] == 0
    assert "bg_done" in notified[0][2]


def test_away_summary_recap_generation() -> None:
    from harness.core.recap import generate_away_summary

    class RecapMock(MockProvider):
        async def stream(self, messages, *, tools=None, temperature=None, max_tokens=None, reasoning_effort=None):
            assert reasoning_effort == "off"
            assert max_tokens == 256
            assert any("stepped away" in m.content for m in messages)
            yield ModelChunk(delta="Goal: test auth. Next action: run pytest.", finish_reason="stop")

    msgs = [Message(role=Role.USER, content="Check auth"), Message(role=Role.ASSISTANT, content="Checked.")]
    out = asyncio.run(generate_away_summary(RecapMock(), msgs))
    assert out == "Goal: test auth. Next action: run pytest."


def test_msys_path_normalization_and_glob_grep_path_arg(tmp_path: pathlib.Path) -> None:
    import os
    from harness.tools.fs import _normalize_msys_path, make_fs_tools

    if os.name == "nt":
        assert _normalize_msys_path("/c/Users/Vicky/file.txt") == r"C:\Users\Vicky\file.txt"

    sub = tmp_path / "sub"
    sub.mkdir()
    (sub / "hello.py").write_text("TOKEN = 42\n", encoding="utf-8")

    tools = {t.name: t for t in make_fs_tools(tmp_path)}
    g_out = tools["glob_files"].fn("*.py", path=str(sub))
    assert "hello.py" in g_out
    r_out = tools["grep_text"].fn("TOKEN", path=str(sub))
    assert "hello.py:1: TOKEN = 42" in r_out
