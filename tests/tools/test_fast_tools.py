# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: tests/test_fast_tools.py - Tests for code_outline, shell_job, recall_memory, and web_search.

from __future__ import annotations

import asyncio
import pathlib
import sys

from harness import Agent, Runtime
from harness.providers.mock import MockProvider
from harness.tools.fs import make_fs_tools
from harness.tools.memory_tools import make_memory_tools
from harness.tools.shell import make_shell_tools
from harness.tools.web import _DDGParser


def test_code_outline_python_and_ts(tmp_path: pathlib.Path) -> None:
    py_file = tmp_path / "sample.py"
    py_file.write_text(
        "class Engine:\n    def run(self):\n        pass\n\nasync def helper():\n    return 1\n",
        encoding="utf-8",
    )
    ts_file = tmp_path / "sample.ts"
    ts_file.write_text(
        "export interface Cfg { x: number }\nexport async function boot() { return 1 }\n",
        encoding="utf-8",
    )
    tools = {t.name: t for t in make_fs_tools(tmp_path)}
    out_py = asyncio.run(tools["code_outline"].fn(path="sample.py"))
    assert "class Engine" in out_py
    assert "def Engine.run" in out_py
    assert "async def helper" in out_py

    out_filtered = asyncio.run(tools["code_outline"].fn(path="sample.py", symbol="helper"))
    assert "helper" in out_filtered
    assert "Engine" not in out_filtered

    out_ts = asyncio.run(tools["code_outline"].fn(path="sample.ts"))
    assert "interface Cfg" in out_ts
    assert "function boot" in out_ts


def test_shell_job_background_lifecycle(tmp_path: pathlib.Path) -> None:
    run_shell, shell_job = make_shell_tools(tmp_path)
    py = f'"{sys.executable}"'
    cmd = f"{py} -c \"import time, sys; print('ready', flush=True); time.sleep(5)\""

    started = asyncio.run(run_shell.fn(command=cmd, background=True))
    assert started.startswith("started job_id=job_")
    job_id = started.split("job_id=")[1].split()[0]

    async def _poll_and_kill() -> tuple[str, str]:
        out = ""
        for _ in range(30):
            await asyncio.sleep(0.15)
            out = await shell_job.fn(action="output", job_id=job_id)
            if "ready" in out:
                break
        killed = await shell_job.fn(action="kill", job_id=job_id)
        return out, killed

    out, killed = asyncio.run(_poll_and_kill())
    assert "ready" in out
    assert f"killed {job_id}" in killed


def test_evan_memory_md_read_write_search(tmp_path: pathlib.Path) -> None:
    from harness.tools.memory_tools import load_auto_memory_context

    mem_tools = {t.name: t for t in make_memory_tools(tmp_path / "mem", workspace_root=tmp_path)}
    assert "empty memory" in asyncio.run(mem_tools["memory_read"].fn(scope="workspace"))
    saved = asyncio.run(mem_tools["memory_write"].fn(content="- prefer pytest -q", scope="workspace"))
    assert "Saved memory" in saved
    read_back = asyncio.run(mem_tools["memory_read"].fn(scope="workspace"))
    assert "prefer pytest -q" in read_back
    hits = asyncio.run(mem_tools["memory_search"].fn(query="pytest"))
    assert "MEMORY.md:1:" in hits
    ctx_txt = load_auto_memory_context(storage_dir=tmp_path / "mem", workspace_root=tmp_path)
    assert "### Workspace Memory" in ctx_txt and "prefer pytest -q" in ctx_txt


def test_ddg_parser_extracts_results() -> None:
    html = (
        '<a class="result__a" href="https://duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fdocs">Example Docs</a>'
        '<a class="result__snippet">Fast reference guide</a>'
    )
    parser = _DDGParser()
    parser.feed(html)
    assert len(parser.results) == 1
    assert parser.results[0]["title"] == "Example Docs"
    assert parser.results[0]["url"] == "https://example.com/docs"
    assert parser.results[0]["snippet"] == "Fast reference guide"


def test_apply_patch_multi_hunk(tmp_path: pathlib.Path) -> None:
    target = tmp_path / "mod.py"
    target.write_text("a = 1\nb = 2\nc = 3\nd = 4\ne = 5\n", encoding="utf-8")
    tools = {t.name: t for t in make_fs_tools(tmp_path)}
    diff = (
        "@@ -1,2 +1,2 @@\n"
        "-a = 1\n"
        "+a = 10\n"
        " b = 2\n"
        "@@ -4,2 +4,2 @@\n"
        " d = 4\n"
        "-e = 5\n"
        "+e = 50\n"
    )
    res = tools["apply_patch"].fn(path="mod.py", diff_text=diff)
    assert "Applied 2 hunk(s)" in res
    assert target.read_text(encoding="utf-8") == "a = 10\nb = 2\nc = 3\nd = 4\ne = 50\n"


def test_ask_user_and_consolidated_tool_counts(tmp_path: pathlib.Path) -> None:
    from harness.core.events import EventBus
    from harness.tools.interaction import make_interaction_tools

    eb = EventBus()
    itools = {t.name: t for t in make_interaction_tools(event_bus=eb, run_id="r1", agent_id="a1", session_id="s1")}
    out = asyncio.run(itools["ask_user"].fn(question="Proceed?", options_json='["Yes", "No"]'))
    assert '"asked": true' in out
    assert eb.replay_since(0)[-1].type == "ui.question"

    rt = Runtime(storage=tmp_path / "s", workspace_root=tmp_path, enable_extensions=True, enable_automations=True)
    assert [t.name for t in rt.automations.tools(runtime=rt)] == ["automation"]
    assert [t.name for t in rt.extensions.tools()] == ["plugin_manage", "mcp_manage"]


def test_mid_loop_steer_continues_same_run(tmp_path: pathlib.Path) -> None:
    from harness.providers.base import ModelChunk

    seen_prompts: list[list[str]] = []

    class SteerableProvider(MockProvider):
        def __init__(self, rt_ref: Runtime, sid: str) -> None:
            super().__init__()
            self._rt = rt_ref
            self._sid = sid
            self._call = 0

        async def stream(self, messages, *, tools=None, temperature=None, max_tokens=None):
            self._call += 1
            seen_prompts.append([m.content for m in messages])
            if self._call == 1:
                sr = self._rt.steer_session(self._sid, "switch to concise mode")
                assert sr["active"] is True
                yield ModelChunk(delta="first step")
            else:
                yield ModelChunk(delta="steered done")

    rt = Runtime(storage=tmp_path / "st", workspace_root=tmp_path, enable_coding_tools=False)
    res = asyncio.run(rt.run(Agent(id="a", model=SteerableProvider(rt, "s_steer")), "start", session_id="s_steer"))
    assert res.steps == 2
    assert res.output == "steered done"
    assert any("switch to concise mode" in c for c in seen_prompts[1])
    assert any(ev.type == "run.steered" for ev in rt.event_bus.replay_since(0))


def test_duplicate_web_fetch_guard_and_budget_fallback(tmp_path: pathlib.Path) -> None:
    from harness.core.types import Budget, ToolCall
    from harness.providers.base import ModelChunk

    class LoopProvider(MockProvider):
        async def stream(self, messages, *, tools=None, temperature=None, max_tokens=None):
            yield ModelChunk(tool_calls=[ToolCall(id="c1", name="web_search", arguments={"query": "same"})])

    rt = Runtime(storage=tmp_path / "lp", workspace_root=tmp_path, enable_coding_tools=False, enable_web_tools=True)
    res = asyncio.run(
        rt.run(
            Agent(id="a", model=LoopProvider(), budget=Budget(max_steps=4)),
            "loop",
            session_id="s_loop",
        )
    )
    assert "[Stopped:" in res.output
    dup_errors = [
        ev.data.get("error", "")
        for ev in rt.event_bus.replay_since(0)
        if ev.type == "tool.result" and not ev.data.get("ok")
    ]
    assert any("Duplicate web_search blocked" in str(e) for e in dup_errors)


def test_inbuilt_browser_cdp_live_if_installed(tmp_path: pathlib.Path) -> None:
    from harness.tools.browser import find_browser_binary, make_browser_tools

    tools = {t.name: t for t in make_browser_tools(tmp_path)}
    assert "browser" in tools
    if not find_browser_binary():
        return

    async def _run() -> None:
        html_file = tmp_path / "page.html"
        html_file.write_text(
            "<html><title>TestPage</title><body>"
            "<input id='q' placeholder='Search'/>"
            "<button id='go' onclick=\"document.title='Clicked:' + document.getElementById('q').value\">Go</button>"
            "</body></html>",
            encoding="utf-8",
        )
        snap = await tools["browser"].fn(action="open", url=html_file.as_uri())
        assert "TestPage" in snap
        assert "@e1" in snap and "@e2" in snap
        filled = await tools["browser"].fn(action="fill", ref="@e1", text="hello")
        assert "filled @e1" in filled
        clicked = await tools["browser"].fn(action="click", ref="@e2")
        assert "clicked @e2" in clicked
        title = await tools["browser"].fn(action="eval", script="document.title")
        assert title == "Clicked:hello"
        shot = await tools["browser"].fn(action="screenshot", path="shot.png")
        assert "Saved screenshot" in shot and (tmp_path / "shot.png").is_file()
        closed = await tools["browser"].fn(action="close")
        assert closed == "browser closed"

    asyncio.run(_run())


def test_evan_parity_markdown_prompt_assembly_and_midstream_steer(tmp_path: pathlib.Path) -> None:
    from harness.core.prompts import DEFAULT_SYSTEM_PROMPT, assemble_system_prompt
    from harness.providers.base import ModelChunk
    from harness.tools.web import html_to_text

    md = html_to_text(
        "<html><body><h1>Title</h1><p style='display:none'>secret</p>"
        "<p>See <a href='https://example.com'>Docs</a></p>"
        "<pre><code>x = 1</code></pre></body></html>"
    )
    assert "# Title" in md
    assert "[Docs](https://example.com)" in md
    assert "```" in md and "x = 1" in md
    assert "secret" not in md

    slim = assemble_system_prompt("${MH_TOOL_GUIDANCE}", {"read_file"})
    assert "Active tools:" in slim
    assert "`read_file`" in slim
    assert "`browser`" not in slim
    assert "# Harness" in DEFAULT_SYSTEM_PROMPT

    seen: list[list[str]] = []

    class MidStreamSteerProvider(MockProvider):
        def __init__(self, rt_ref: Runtime, sid: str) -> None:
            super().__init__()
            self._rt = rt_ref
            self._sid = sid
            self._n = 0

        async def stream(self, messages, *, tools=None, temperature=None, max_tokens=None):
            self._n += 1
            seen.append([m.content for m in messages])
            if self._n == 1:
                yield ModelChunk(delta="partial ")
                self._rt.steer_session(self._sid, "pivot now")
                yield ModelChunk(delta="should not appear")
            else:
                yield ModelChunk(delta="pivoted")

    rt = Runtime(storage=tmp_path / "ms", workspace_root=tmp_path, enable_coding_tools=False)
    res = asyncio.run(rt.run(Agent(id="a", model=MidStreamSteerProvider(rt, "s_ms")), "go", session_id="s_ms"))
    assert res.output == "pivoted"
    assert any("[interrupted by user steering]" in c for c in seen[1])
    assert any("pivot now" in c for c in seen[1])


def test_static_system_prompt_no_cross_session_leak_and_empty_synth_guard(tmp_path: pathlib.Path) -> None:
    from harness.core.types import Role, ToolCall
    from harness.providers.base import ModelChunk

    seen_sys: list[str] = []

    class EmptyAfterToolProvider(MockProvider):
        def __init__(self) -> None:
            super().__init__()
            self._n = 0

        async def stream(self, messages, *, tools=None, temperature=None, max_tokens=None):
            self._n += 1
            for m in messages:
                if m.role == Role.SYSTEM:
                    seen_sys.append(m.content)
            if self._n == 1:
                yield ModelChunk(tool_calls=[ToolCall(id="t1", name="todo_read", arguments={})])
            elif self._n == 2:
                yield ModelChunk(delta="")
            else:
                yield ModelChunk(delta="Synthesized answer")

    rt = Runtime(storage=tmp_path / "ev", workspace_root=tmp_path, enable_coding_tools=False, enable_todo=True)
    # Seed an unrelated session episode
    rt._memory_manager.record_episode(
        namespace="default",
        agent_id="a_old",
        session_id="s_old",
        kind="fact",
        summary="secret_embryohotel_db",
        outcome="ok",
    )
    res = asyncio.run(
        rt.run(
            Agent(id="a", model=EmptyAfterToolProvider(), instructions="STATIC_SYS"),
            "check todo",
            session_id="s_clean",
        )
    )
    assert res.output == "Synthesized answer"
    assert res.steps == 3
    assert all(s == "STATIC_SYS" for s in seen_sys)
    assert all("secret_embryohotel_db" not in s for s in seen_sys)


def test_skill_catalog_and_skill_loader_tool(tmp_path: pathlib.Path) -> None:
    from harness.core.types import ToolCall
    from harness.providers.base import ModelChunk

    sdir = tmp_path / ".zeroharness" / "skills" / "demo-skill"
    sdir.mkdir(parents=True)
    (sdir / "SKILL.md").write_text(
        "---\nname: demo-skill\ndescription: Helps with demo tasks.\n---\n# Demo\nRun demo step 1.\n",
        encoding="utf-8",
    )

    seen_ctx: list[str] = []

    class SkillCaller(MockProvider):
        def __init__(self) -> None:
            super().__init__()
            self._n = 0

        async def stream(self, messages, *, tools=None, temperature=None, max_tokens=None):
            self._n += 1
            seen_ctx.extend(m.content for m in messages)
            if self._n == 1:
                yield ModelChunk(tool_calls=[ToolCall(id="sk1", name="skill", arguments={"name": "demo-skill"})])
            else:
                yield ModelChunk(delta="skill applied")

    rt = Runtime(storage=tmp_path / "st", workspace_root=tmp_path, enable_coding_tools=False)
    res = asyncio.run(rt.run(Agent(id="a", model=SkillCaller()), "use demo skill", session_id="s_skill"))
    assert res.output == "skill applied"
    assert any("<available_skills>" in c and "demo-skill: Helps with demo tasks." in c for c in seen_ctx)
    assert any("Run demo step 1." in c for c in seen_ctx)


def test_force_steer_interrupts_running_tool_and_cancel_steer(tmp_path: pathlib.Path) -> None:
    from harness import tool
    from harness.core.types import ToolCall
    from harness.providers.base import ModelChunk

    tool_started = asyncio.Event()
    tool_cancelled = False

    @tool(access="read")
    async def slow_tool(note: str = "") -> str:
        nonlocal tool_cancelled
        tool_started.set()
        try:
            await asyncio.sleep(30.0)
            return f"finished:{note}"
        except asyncio.CancelledError:
            tool_cancelled = True
            raise

    seen_prompts: list[list[str]] = []

    class SlowToolProvider(MockProvider):
        def __init__(self) -> None:
            super().__init__()
            self._n = 0

        async def stream(self, messages, *, tools=None, temperature=None, max_tokens=None):
            self._n += 1
            seen_prompts.append([m.content for m in messages])
            if self._n == 1:
                yield ModelChunk(tool_calls=[ToolCall(id="call_slow", name="slow_tool", arguments={"note": "wait"})])
            else:
                yield ModelChunk(delta="steered_after_tool_abort")

    async def _run() -> None:
        rt = Runtime(storage=tmp_path / "fs", workspace_root=tmp_path, enable_coding_tools=False)
        agent = Agent(id="a", model=SlowToolProvider(), tools=(slow_tool,))
        run_task = asyncio.create_task(rt.run(agent, "start slow", session_id="s_fs"))
        await asyncio.wait_for(tool_started.wait(), timeout=5.0)

        # 1. Queue without force -> does NOT interrupt slow_tool, and cancel_steer drops it cleanly
        q1 = rt.steer_session("s_fs", "cancelled steer", force=False)
        assert q1["queued"] == 1 and q1["forced"] is False
        c1 = rt.cancel_steer("s_fs")
        assert c1["cancelled"] == 1
        assert not tool_cancelled

        # 2. Queue + force steer -> immediately aborts slow_tool and redirects next step
        q2 = rt.steer_session("s_fs", "abort tool and pivot", force=False)
        assert q2["queued"] == 1 and q2["forced"] is False
        f2 = rt.steer_session("s_fs", "", force=True)
        assert f2["forced"] is True

        res = await asyncio.wait_for(run_task, timeout=5.0)
        assert res.output == "steered_after_tool_abort"
        assert tool_cancelled is True
        assert any("Interrupted by user force-steer." in c for c in seen_prompts[1])
        assert any("abort tool and pivot" in c for c in seen_prompts[1])
        assert all("cancelled steer" not in c for c in seen_prompts[1])
        rt.close()

    asyncio.run(_run())


def test_force_steer_interrupts_silent_thinking_stream(tmp_path: pathlib.Path) -> None:
    from harness.providers.base import ModelChunk

    stream_started = asyncio.Event()
    seen: list[list[str]] = []

    class SilentThinkingProvider(MockProvider):
        def __init__(self) -> None:
            super().__init__()
            self._n = 0

        async def stream(self, messages, *, tools=None, temperature=None, max_tokens=None):
            self._n += 1
            seen.append([m.content for m in messages])
            if self._n == 1:
                stream_started.set()
                yield ModelChunk(thinking="deep thinking...")
                await asyncio.sleep(30.0)
                yield ModelChunk(delta="never reached")
            else:
                yield ModelChunk(delta="steered_from_thinking")

    async def _run() -> None:
        rt = Runtime(storage=tmp_path / "ft", workspace_root=tmp_path, enable_coding_tools=False)
        agent = Agent(id="a", model=SilentThinkingProvider())
        run_task = asyncio.create_task(rt.run(agent, "think long", session_id="s_ft"))
        await asyncio.wait_for(stream_started.wait(), timeout=5.0)
        await asyncio.sleep(0.05)
        rt.steer_session("s_ft", "stop thinking and answer", force=True)
        res = await asyncio.wait_for(run_task, timeout=5.0)
        assert res.output == "steered_from_thinking"
        assert any("stop thinking and answer" in c for c in seen[1])
        rt.close()

    asyncio.run(_run())
