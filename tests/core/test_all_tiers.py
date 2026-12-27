# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: tests/core/test_all_tiers.py - Comprehensive tests covering Tiers 1, 2, 3, and 4.

from __future__ import annotations

import json
import pathlib
import pytest

from harness.context.cache_break import PromptCacheTracker
from harness.context.compaction import (
    SessionMemoryCompactConfig,
    session_memory_compact,
    time_based_micro_compact,
)
from harness.context.output_styles import load_output_styles, resolve_output_style
from harness.context.side_question import find_btw_trigger_positions, run_side_question
from harness.core.agent import Agent
from harness.core.runtime import Runtime
from harness.core.types import Message, Role, ToolCall
from harness.extensibility.commands import execute_slash_command
from harness.extensibility.hooks import HookDecision, HookRegistry
from harness.providers.base import ModelResponse
from harness.providers.mock import MockProvider
from harness.security.secret_scanner import redact_secrets, scan_for_secrets
from harness.services.extract_memories import MemoryExtractor, has_memory_writes_since
from harness.services.lsp_feedback import LSPDiagnosticRegistry
from harness.services.magic_docs import MagicDocsRegistry, detect_magic_doc_header
from harness.services.os_integration import SleepInhibitor, format_terminal_notification
from harness.services.session_search import search_sessions
from harness.services.summaries import generate_agent_progress_summary, generate_tool_use_summary
from harness.swarm.coordinator import format_task_notification, get_coordinator_system_prompt, is_coordinator_mode, set_coordinator_mode
from harness.swarm.delegation import SubagentDelegator
from harness.tools.deferred_tools import make_deferred_tools
from harness.tools.memory_tools import make_memory_tools


def test_tier1_secret_scanner_and_memory_guard(tmp_path: pathlib.Path) -> None:
    gh_token = "ghp_" + "A" * 36
    aws_key = "AKIA" + "B" * 16
    text = f"Using {gh_token} and {aws_key} for CI"

    hits = scan_for_secrets(text)
    ids = {h.rule_id for h in hits}
    assert "github-pat" in ids
    assert "aws-access-token" in ids

    redacted = redact_secrets(text)
    assert gh_token not in redacted
    assert aws_key not in redacted
    assert "[REDACTED]" in redacted

    # MemoryTool refuses saving secrets
    import asyncio

    mtools = {t.name: t for t in make_memory_tools(tmp_path, workspace_root=tmp_path)}
    err = asyncio.run(mtools["memory_write"].fn(content=f"My token is {gh_token}", memory_type="reference"))
    assert "Refused to save memory containing secret" in err
    assert gh_token not in err


def test_tier1_cache_break_tracker_and_compaction() -> None:
    tracker = PromptCacheTracker()
    tools_v1 = [{"type": "function", "function": {"name": "read_file", "description": "Read"}}]
    tools_v2 = [
        {"type": "function", "function": {"name": "read_file", "description": "Read v2"}},
        {"type": "function", "function": {"name": "edit_file", "description": "Edit"}},
    ]
    assert tracker.record_request("s1", system_prompt="sys", tool_schemas=tools_v1, model="m1", effort="high", now_ts=100.0) is None
    tracker.record_response("s1", cache_read_tokens=10_000)

    rep = tracker.record_request("s1", system_prompt="sys updated", tool_schemas=tools_v2, model="m1", effort="max", now_ts=120.0)
    assert rep is not None and rep.broke is True
    assert "edit_file" in rep.added_tools
    assert "read_file" in rep.changed_tool_schemas
    assert rep.effort_changed is True
    tracker.record_response("s1", cache_read_tokens=2_000)
    assert len(tracker.history) == 1
    assert "Recent cache breaks" in tracker.format_status("s1")

    # Instant session_memory_compact + time_based_micro_compact
    msgs = [Message(role=Role.SYSTEM, content="sys")]
    for i in range(12):
        msgs.append(Message(role=Role.USER, content=f"user turn {i} " + ("x" * 200)))
        msgs.append(Message(role=Role.TOOL, content="tool output " + ("y" * 800), name="read_file", tool_call_id=f"c{i}"))
        msgs.append(Message(role=Role.ASSISTANT, content=f"assistant turn {i} " + ("z" * 200)))

    comp = session_memory_compact(
        msgs,
        "# Current State\nWorking on auth module.",
        config=SessionMemoryCompactConfig(min_tokens=100, min_text_block_messages=3, max_tokens=2000),
    )
    assert comp is not None
    assert len(comp) < len(msgs)
    assert any("SessionMemory Snapshot" in m.content for m in comp)

    mc = time_based_micro_compact(msgs, idle_seconds=600.0, threshold_seconds=300.0, keep_recent_tool_results=2)
    cleared = [m for m in mc if m.role == Role.TOOL and "cleared after 600s idle" in m.content]
    assert len(cleared) == 10


@pytest.mark.asyncio
async def test_tier1_extract_memories_side_question_lsp_summaries_coordinator_and_stop_hooks(tmp_path: pathlib.Path) -> None:
    # 1. Background memory extraction + mutual exclusion
    mem_dir = tmp_path / "mem"
    extractor = MemoryExtractor(mem_dir, min_new_messages=2)
    prov = MockProvider([
        ModelResponse(
            content=json.dumps([
                {
                    "slug": "prefer-pytest",
                    "type": "feedback",
                    "title": "Use pytest",
                    "description": "Always run pytest -q",
                    "body": "User prefers pytest -q for verification.",
                }
            ])
        )
    ])
    convo = [
        Message(role=Role.USER, content="Always run pytest -q when verifying fixes."),
        Message(role=Role.ASSISTANT, content="Got it, I will run pytest -q."),
    ]
    res = await extractor.extract_if_due("s1", convo, prov)
    assert res.skipped is False
    assert "prefer-pytest.md" in res.saved_files
    assert (mem_dir / "MEMORY.md").is_file()
    assert has_memory_writes_since(
        [Message(role=Role.ASSISTANT, content="", tool_calls=[ToolCall(id="1", name="memory_write", arguments={})])],
        0,
    )

    # 2. Side question (/btw)
    assert find_btw_trigger_positions("/btw what port is used?")[0]["word"] == "/btw"
    sq_prov = MockProvider([ModelResponse(content="Port 8765.")])
    sq = await run_side_question(sq_prov, convo, "What port?")
    assert "8765" in sq.response

    # 3. Passive LSP diagnostic feedback
    lsp_reg = LSPDiagnosticRegistry()
    lsp_reg.publish({
        "uri": "file:///tmp/app.py",
        "diagnostics": [{"severity": 1, "message": "Undefined name foo", "range": {"start": {"line": 9, "character": 4}}, "source": "pyright"}],
    })
    rem = lsp_reg.drain_reminder()
    assert "Undefined name foo" in rem
    assert lsp_reg.drain_reminder() == ""

    # 4. Tool & agent summaries
    tlabel = await generate_tool_use_summary([{"name": "read_file", "input": {"path": "src/auth.py"}}])
    assert tlabel == "Read auth.py"
    alabel = await generate_agent_progress_summary([
        Message(role=Role.USER, content="check"),
        Message(role=Role.ASSISTANT, content="", tool_calls=[ToolCall(id="c1", name="edit_file", arguments={"path": "src/auth.py"})]),
    ])
    assert alabel == "Editing auth.py"

    # 5. Coordinator mode
    set_coordinator_mode(True)
    try:
        assert is_coordinator_mode() is True
        cp = get_coordinator_system_prompt(worker_tools=["read_file", "run_shell"])
        assert "Coordinator Mode" in cp
        xml = format_task_notification("t1", status="completed", summary="Done", result="OK")
        assert "<task-id>t1</task-id>" in xml
    finally:
        set_coordinator_mode(False)

    # 6. Stop hooks & lifecycle hooks
    hooks = HookRegistry()
    hooks.on_stop(lambda ctx: HookDecision(allow=False, reason="Run pytest before stopping"))
    hooks.on_lifecycle("PreCompact", lambda ctx: HookDecision(extra_context="keep auth notes"))
    stop_res = await hooks.run_stop_hooks({"session_id": "s1"})
    assert stop_res.blocking_errors == ["Run pytest before stopping"]
    lc_res = await hooks.run_lifecycle("PreCompact", {})
    assert lc_res == ["keep auth notes"]


@pytest.mark.asyncio
async def test_tier2_magic_docs_output_styles_session_search_and_commands(tmp_path: pathlib.Path) -> None:
    # 1. MagicDocs
    doc = tmp_path / "ARCH.md"
    doc.write_text("# MAGIC DOC: Architecture\n_Keep module map current._\n\nOld text\n", encoding="utf-8")
    hdr = detect_magic_doc_header(doc.read_text(encoding="utf-8"))
    assert hdr is not None and hdr.title == "Architecture" and "Keep module map" in hdr.instructions
    reg = MagicDocsRegistry()
    reg.register_if_magic(doc, doc.read_text(encoding="utf-8"))
    updated = await reg.update_all(
        MockProvider([ModelResponse(content="# MAGIC DOC: Architecture\n_Keep module map current._\n\nNew text")]),
        [Message(role=Role.USER, content="Updated module map")],
    )
    assert len(updated) == 1
    assert "New text" in doc.read_text(encoding="utf-8")

    # 2. Custom Output Styles
    style_dir = tmp_path / ".micro_harness" / "output-styles"
    style_dir.mkdir(parents=True)
    (style_dir / "pirate.md").write_text("---\nname: pirate\ndescription: Speak like a pirate\n---\nAlways say Ahoy.\n", encoding="utf-8")
    styles = load_output_styles(tmp_path)
    assert "pirate" in styles
    assert resolve_output_style("pirate", tmp_path).prompt == "Always say Ahoy."

    # 3. Session Search
    ranked = await search_sessions(
        "auth",
        [
            {"session_id": "s1", "summary": "UI polish", "tag": "frontend"},
            {"session_id": "s2", "summary": "Fix JWT login", "tag": "auth"},
        ],
    )
    assert ranked[0]["session_id"] == "s2"

    # 4. New Slash Commands (/stats, /files, /tag, /resume, /coordinator, /cache, /btw)
    rt = Runtime(storage=tmp_path / "rt", workspace_root=tmp_path)
    agent = Agent(id="a", model=MockProvider([ModelResponse(content="Quick answer!")]))
    try:
        r_tag = await execute_slash_command("/tag security", runtime=rt, session_id="s1", agent=agent)
        assert r_tag["ok"] is True and r_tag["tag"] == "security"
        r_stats = await execute_slash_command("/stats", runtime=rt, session_id="s1", agent=agent)
        assert r_stats["ok"] is True and "Session Stats" in r_stats["output"]
        r_btw = await execute_slash_command("/btw what is 2+2", runtime=rt, session_id="s1", agent=agent)
        assert r_btw["ok"] is True and r_btw["ephemeral"] is True
        r_coord = await execute_slash_command("/coordinator on", runtime=rt, session_id="s1", agent=agent)
        assert r_coord["coordinator"] is True
        await execute_slash_command("/coordinator off", runtime=rt, session_id="s1", agent=agent)
    finally:
        rt.close()

    # 5. Tier 3 Python OS integration helpers
    inh = SleepInhibitor()
    inh.acquire()
    assert inh.active is True
    inh.release()
    assert inh.active is False
    assert "Micro Harness: Hi" in format_terminal_notification("Hi", channel="iterm2")


@pytest.mark.asyncio
async def test_tier4_specialized_tools(tmp_path: pathlib.Path) -> None:
    rt = Runtime(storage=tmp_path / "rt", workspace_root=tmp_path)
    try:
        tools = {t.name: t for t in make_deferred_tools(tmp_path, runtime=rt, session_id="s_t4")}

        # 1. Persistent REPLTool
        r1 = json.loads(tools["repl_eval"].fn(code="x = 21 * 2"))
        assert r1["ok"] is True
        r2 = json.loads(tools["repl_eval"].fn(code="x + 8"))
        assert r2["ok"] is True and r2["result"] == "50"
        r3 = json.loads(tools["repl_reset"].fn())
        assert r3["reset"] is True

        # 2. SendUserFileTool
        artifact = tmp_path / "out.csv"
        artifact.write_text("a,b\n1,2\n", encoding="utf-8")
        sf = json.loads(await tools["send_user_file"].fn(file_path=str(artifact), caption="Results CSV"))
        assert sf["delivered"] is True and sf["name"] == "out.csv"
        assert any(e.type == "ui.file" for e in rt.event_bus.replay_since(0))

        # 3. SnipTool
        scoped = rt.memory.scope(agent_id="default", session_id="s_t4")
        scoped.ensure_session()
        for i in range(10):
            scoped.append_session_message(Message(role=Role.USER, content=f"msg {i} " + "a" * 80))
        sn = json.loads(tools["snip_context"].fn(keep_recent=3, reason="trim noise"))
        assert sn["snipped"] is True and sn["removed_messages"] == 7

        # 4. VerifyPlanExecutionTool
        vp = json.loads(tools["verify_plan_execution"].fn(expected_files=["out.csv"], verify_command="python -c \"print('ok')\""))
        assert vp["passed"] is True and vp["verify_exit_code"] == 0

        # 5. WorkflowTool (parallel topological DAG)
        delegator = SubagentDelegator(rt, default_model=MockProvider([ModelResponse(content="step ok")]))
        rt._delegators["s_t4"] = delegator
        wf = json.loads(
            await tools["run_workflow"].fn(
                name="audit",
                steps=[
                    {"id": "a", "prompt": "Scan A", "role": "Explore"},
                    {"id": "b", "prompt": "Scan B", "role": "Explore"},
                    {"id": "c", "prompt": "Synthesize", "depends_on": ["a", "b"]},
                ],
            )
        )
        assert wf["ok"] is True and wf["waves"] == 2
        assert set(wf["results"].keys()) == {"a", "b", "c"}
    finally:
        rt.close()


@pytest.mark.asyncio
async def test_loop_command_parsing_cron_conversion_and_lifecycle(tmp_path: pathlib.Path) -> None:
    from harness.services.loop import USAGE_MESSAGE, interval_to_cron, parse_loop_args

    # Rule 1: leading interval token
    p1 = parse_loop_args("5m /babysit-prs")
    assert p1 is not None and p1.interval == "5m" and p1.prompt == "/babysit-prs" and p1.rule == "leading"

    # Rule 2: trailing "every" clause
    p2 = parse_loop_args("check the deploy every 20m")
    assert p2 is not None and p2.interval == "20m" and p2.prompt == "check the deploy" and p2.rule == "trailing_every"
    p3 = parse_loop_args("run tests every 5 minutes")
    assert p3 is not None and p3.interval == "5m" and p3.prompt == "run tests" and p3.rule == "trailing_every"

    # Rule 3: default 10m (including "every" NOT followed by a time expression)
    p4 = parse_loop_args("check the deploy")
    assert p4 is not None and p4.interval == "10m" and p4.prompt == "check the deploy" and p4.rule == "default"
    p5 = parse_loop_args("check every PR")
    assert p5 is not None and p5.interval == "10m" and p5.prompt == "check every PR" and p5.rule == "default"

    # Empty prompt -> None (show usage)
    assert parse_loop_args("") is None
    assert parse_loop_args("5m") is None

    # Interval -> cron conversions & rounding
    assert interval_to_cron("5m").cron == "*/5 * * * *"
    assert interval_to_cron("30s").cron == "*/1 * * * *"
    assert interval_to_cron("7m").rounded_note != ""
    assert interval_to_cron("2h").cron == "0 */2 * * *"
    assert interval_to_cron("1d").cron == "0 0 */1 * *"

    # End-to-end /loop slash command scheduling + list + stop
    rt = Runtime(storage=tmp_path / "rt", workspace_root=tmp_path, enable_automations=True)
    agent = Agent(id="a", model=MockProvider([ModelResponse(content="Deploy looks healthy.")]))
    try:
        u = await execute_slash_command("/loop", runtime=rt, session_id="s_loop", agent=agent)
        assert u["ok"] is True and USAGE_MESSAGE[:20] in u["output"]

        r = await execute_slash_command("/loop 5m check the deploy", runtime=rt, session_id="s_loop", agent=agent)
        assert r["ok"] is True
        assert r["cron"] == "*/5 * * * *"
        assert r["run_prompt"] == "check the deploy"
        assert "Scheduled recurring loop" in r["output"]
        jid = r["job_id"]

        lst = await execute_slash_command("/loop list", runtime=rt, session_id="s_loop", agent=agent)
        assert jid in lst["output"]

        stp = await execute_slash_command(f"/loop stop {jid}", runtime=rt, session_id="s_loop", agent=agent)
        assert stp["ok"] is True and stp["deleted_id"] == jid
    finally:
        rt.close()

