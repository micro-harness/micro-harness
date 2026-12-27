# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: tests/test_tools_parity.py - Unit tests for full tool-by-tool parity (Read, Edit, Glob, Grep, Bash semantics, Cron, ToolSearch, Config).

from __future__ import annotations

import json
import os
import pathlib
import time

import pytest

from harness.core.automations import AutomationManager
from harness.core.runtime import Runtime
from harness.tools.base import tool as make_tool
from harness.tools.deferred_tools import make_deferred_tools
from harness.tools.fs import make_fs_tools
from harness.tools.registry import ToolRegistry
from harness.tools.shell import interpret_command_result
from harness.tools.tool_search import make_tool_search_tool


def test_fs_tools_read_edit_glob_grep_parity(tmp_path: pathlib.Path) -> None:
    tools = {t.name: t for t in make_fs_tools(tmp_path)}

    # 1. Read: empty, binary, offset/limit
    empty_f = tmp_path / "empty.txt"
    empty_f.write_text("", encoding="utf-8")
    assert "empty contents" in tools["read_file"].fn("empty.txt")

    bin_f = tmp_path / "bin.dat"
    bin_f.write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\x00")
    assert "Binary file" in tools["read_file"].fn("bin.dat")

    src = tmp_path / "sample.py"
    src.write_text("alpha = 1\nbeta = 2\nalpha = 1\ngamma = 3\n", encoding="utf-8")
    out_slice = tools["read_file"].fn("sample.py", offset=2, limit=2)
    assert "2: beta = 2" in out_slice and "3: alpha = 1" in out_slice
    assert "Showing lines 2-3 of 4" in out_slice

    # 2. Edit: same-string guard + non-unique guard + replace_all
    with pytest.raises(ValueError, match="exactly the same"):
        tools["edit_file"].fn("sample.py", "beta = 2", "beta = 2")

    with pytest.raises(ValueError, match="Found 2 matches"):
        tools["edit_file"].fn("sample.py", "alpha = 1", "alpha = 9")

    rep_all = tools["edit_file"].fn("sample.py", "alpha = 1", "alpha = 9", replace_all=True)
    assert "Replaced 2 occurrences" in rep_all

    # 3. Glob: mtime newest-first + error on missing dir
    old_f = tmp_path / "old.py"
    old_f.write_text("x = 1\n", encoding="utf-8")
    os.utime(old_f, (time.time() - 600, time.time() - 600))
    new_f = tmp_path / "new.py"
    new_f.write_text("x = 2\n", encoding="utf-8")
    g_out = tools["glob_files"].fn("*.py").splitlines()
    assert g_out.index("new.py") < g_out.index("old.py")
    assert "Directory does not exist" in tools["glob_files"].fn("*.py", path="does_not_exist")

    # 4. Grep: output_mode (files_with_matches, count, content), case_insensitive, file_type, head_limit/offset
    md_f = tmp_path / "notes.md"
    md_f.write_text("ALPHA note\n", encoding="utf-8")
    assert "notes.md" in tools["grep_text"].fn("alpha", case_insensitive=True, output_mode="files_with_matches")
    assert "notes.md" not in tools["grep_text"].fn("alpha", case_insensitive=True, file_type="py", output_mode="files_with_matches")
    cnt_out = tools["grep_text"].fn("alpha", output_mode="count")
    assert "sample.py: 2" in cnt_out


def test_bash_command_semantics_parity() -> None:
    assert interpret_command_result("grep foo bar.py", 1) == (False, "No matches found")
    assert interpret_command_result("rg foo .", 1) == (False, "No matches found")
    assert interpret_command_result("rg foo .", 2)[0] is True
    assert interpret_command_result("diff a.txt b.txt", 1) == (False, "Files differ")
    assert interpret_command_result("find . -name '*.py'", 1) == (False, "Some directories were inaccessible")
    assert interpret_command_result("test -f missing", 1) == (False, "Condition is false")
    assert interpret_command_result("python fail.py", 1)[0] is True


@pytest.mark.asyncio
async def test_cron_tool_search_and_config_parity(tmp_path: pathlib.Path) -> None:
    rt = Runtime(storage=tmp_path)
    try:
        mgr = AutomationManager(storage_dir=tmp_path)
        atools = {t.name: t for t in (*mgr.tools(runtime=rt, session_id="s_cron"), *mgr.cron_tools(runtime=rt, session_id="s_cron"))}
        assert {"automation", "cron_create", "cron_list", "cron_delete"}.issubset(atools.keys())

        msg = await atools["cron_create"].fn(cron="*/5 * * * *", prompt="Check build", recurring=True)
        assert "Scheduled recurring job" in msg
        lst = json.loads(await atools["cron_list"].fn())
        assert lst["count"] == 1
        jid = lst["jobs"][0]["id"]
        d_res = json.loads(await atools["cron_delete"].fn(id=jid))
        assert d_res["deleted"] is True

        # ToolSearch `+required` filtering + max_results alias
        reg = ToolRegistry()

        @make_tool(name="web_fetch", description="fetch url content", defer_loading=True)
        def _wf() -> str:
            return ""

        @make_tool(name="web_search", description="search internet", defer_loading=True)
        def _ws() -> str:
            return ""

        @make_tool(name="file_fetch", description="local fetch", defer_loading=True)
        def _ff() -> str:
            return ""

        reg.register(_wf)
        reg.register(_ws)
        reg.register(_ff)
        ts = make_tool_search_tool(reg)
        res = json.loads(ts.fn(query="+web fetch", max_results=5))
        assert res["activated"][0] == "web_fetch"
        assert "file_fetch" not in res["activated"]

        # ConfigManage extended supported settings + xhigh/max effort
        dtools = {t.name: t for t in make_deferred_tools(tmp_path, runtime=rt, session_id="s_cfg")}
        r_set = json.loads(await dtools["config_manage"].fn(setting="thinking_depth", value="xhigh"))
        assert r_set["success"] is True and r_set["value"] == "xhigh"
        r_bool = json.loads(await dtools["config_manage"].fn(setting="autoDreamEnabled", value=True))
        assert r_bool["success"] is True and r_bool["value"] is True
        r_bad = json.loads(await dtools["config_manage"].fn(setting="outputStyle", value="invalid"))
        assert r_bad["success"] is False
    finally:
        rt.close()


@pytest.mark.asyncio
async def test_team_task_brief_and_notebook_parity(tmp_path: pathlib.Path) -> None:
    from harness.providers.base import ModelResponse
    from harness.providers.mock import MockProvider
    from harness.swarm.delegation import SubagentDelegator
    from harness.tools.extra_tools import make_extra_tools

    rt = Runtime(storage=tmp_path)
    try:
        dtools = {t.name: t for t in make_deferred_tools(tmp_path, runtime=rt, session_id="s_team")}
        etools = {t.name: t for t in make_extra_tools(tmp_path, runtime=rt, session_id="s_team")}

        # 1. Task bidirectional blocks/blockedBy + metadata merge/delete + statusChange
        t1 = json.loads(dtools["task_create"].fn(subject="Design API"))["id"]
        t2 = json.loads(dtools["task_create"].fn(subject="Write tests"))["id"]
        upd = json.loads(
            dtools["task_update"].fn(
                task_id=t1,
                status="in_progress",
                add_blocks=[t2],
                metadata={"priority": "high", "drop_me": 1},
            )
        )
        assert upd["success"] is True
        assert upd["statusChange"] == {"from": "pending", "to": "in_progress"}
        t2_data = json.loads(dtools["task_get"].fn(task_id=t2))
        assert t1 in t2_data["blockedBy"]
        upd2 = json.loads(dtools["task_update"].fn(task_id=t1, metadata={"drop_me": None}))
        assert "drop_me" not in upd2["task"]["metadata"]

        # 2. Team create (disk persisted) + Subagent joining team + task_output + team_delete
        tm = json.loads(dtools["team_create"].fn(team_name="alpha", description="Core swarm"))
        assert tm["success"] is True
        tname = tm["team_name"]
        assert pathlib.Path(tm["team_file_path"]).is_file()

        delegator = SubagentDelegator(rt, default_model=MockProvider([ModelResponse(content="Worker done.")]))
        rt._delegators["s_team"] = delegator
        handle = await delegator.spawn("Check module", role="Explore", team_name=tname)
        assert handle._task is not None
        out_res = json.loads(await dtools["task_output"].fn(task_id=handle.task_id, block=True, timeout_seconds=5.0))
        assert out_res["retrieval_status"] == "success"
        assert "Worker done." in out_res["task"]["output"]

        # SendMessage broadcast + durable team.message event
        sm = json.loads(await dtools["send_message"].fn(to="*", message="Sync check", summary="Sync"))
        assert sm["sent"] is True
        assert any(e.type == "team.message" for e in rt.event_bus.replay_since(0))

        td = json.loads(dtools["team_delete"].fn(team_name=tname))
        assert td["success"] is True

        # 3. Brief with real attachment + ui.brief event
        att = tmp_path / "report.txt"
        att.write_text("hello", encoding="utf-8")
        br = json.loads(await dtools["brief_user"].fn(message="Audit ready", attachments=[str(att)], status="proactive"))
        assert br["briefed"] is True
        assert br["attachments"][0]["size"] == 5
        assert any(e.type == "ui.brief" for e in rt.event_bus.replay_since(0))

        # 4. NotebookEdit with cell_id replace, insert, delete
        nb = tmp_path / "demo.ipynb"
        nb.write_text(
            json.dumps({"cells": [{"id": "c0", "cell_type": "code", "metadata": {}, "source": ["x = 1\n"]}], "metadata": {}, "nbformat": 4, "nbformat_minor": 5}),
            encoding="utf-8",
        )
        r_upd = etools["notebook_edit"].fn(notebook_path=str(nb), cell_id="c0", new_source="x = 42\n")
        assert "Updated cell c0" in r_upd
        r_ins = etools["notebook_edit"].fn(notebook_path=str(nb), cell_id="c0", new_source="# Title", edit_mode="insert", cell_type="markdown")
        assert "Inserted cell" in r_ins
        r_del = etools["notebook_edit"].fn(notebook_path=str(nb), cell_id="c0", new_source="", edit_mode="delete")
        assert "Deleted cell c0" in r_del
    finally:
        rt.close()


def test_per_tool_folder_structure_imports_and_runtime_order(tmp_path: pathlib.Path) -> None:
    """Every per-tool folder imports cleanly and preserves exact facade tool ordering & shared state."""
    import importlib

    expected_packages = [
        "AgentTool",
        "AskUserQuestionTool",
        "BashTool",
        "BriefTool",
        "BrowserTool",
        "CodeModeTool",
        "ConfigTool",
        "CronTool",
        "FileEditTool",
        "FileReadTool",
        "FileWriteTool",
        "GenUITool",
        "GlobTool",
        "GrepTool",
        "LSPTool",
        "MCPTool",
        "MemoryTool",
        "MonitorTool",
        "NotebookEditTool",
        "PlanModeTool",
        "REPLTool",
        "SendMessageTool",
        "SendUserFileTool",
        "SleepTool",
        "SnipTool",
        "TaskTools",
        "TeamTools",
        "TodoTool",
        "ToolSearchTool",
        "VerifyPlanExecutionTool",
        "WebTools",
        "WorkflowTool",
        "WorktreeTool",
        "shared",
    ]
    for pkg in expected_packages:
        mod = importlib.import_module(f"harness.tools.{pkg}")
        assert mod is not None

    # Every lazy and eager symbol in harness.tools.__all__ resolves cleanly
    import harness.tools as tools_pkg

    for sym in tools_pkg.__all__:
        assert getattr(tools_pkg, sym) is not None

    # Exact KV-cache tool order preserved by facades
    fs_names = [t.name for t in make_fs_tools(tmp_path)]
    assert fs_names == [
        "read_file",
        "read_files",
        "write_file",
        "edit_file",
        "multi_edit",
        "glob_files",
        "grep_text",
        "code_outline",
        "apply_patch",
        "create_worktree",
    ]
    deferred_names = [t.name for t in make_deferred_tools(tmp_path)]
    assert deferred_names == [
        "config_manage",
        "exit_worktree",
        "task_create",
        "task_get",
        "task_list",
        "task_update",
        "task_output",
        "task_stop",
        "team_create",
        "team_delete",
        "send_message",
        "list_mcp_resources",
        "read_mcp_resource",
        "monitor",
        "brief_user",
        "repl_eval",
        "repl_reset",
        "send_user_file",
        "snip_context",
        "verify_plan_execution",
        "run_workflow",
    ]
    from harness.tools.extra_tools import make_extra_tools

    extra_names = [t.name for t in make_extra_tools(tmp_path)]
    assert extra_names == [
        "schedule_wakeup",
        "enter_plan_mode",
        "exit_plan_mode",
        "notebook_edit",
        "sleep_wait",
    ]

    # Shared FileReadTracker catches external modification between read_file and edit_file
    f = tmp_path / "stale.py"
    f.write_text("x = 1\n", encoding="utf-8")
    fs_map = {t.name: t for t in make_fs_tools(tmp_path)}
    assert "x = 1" in fs_map["read_file"].fn("stale.py")
    import os, time

    f.write_text("x = 2\n", encoding="utf-8")
    future = time.time() + 5.0
    os.utime(f, (future, future))
    with pytest.raises(ValueError, match="modified externally"):
        fs_map["edit_file"].fn("stale.py", "x = 2", "x = 3")


def test_domain_packages_and_core_aliases() -> None:
    """Every reorganized domain package imports cleanly and matches its harness.core.* alias object."""
    import importlib

    checks = [
        ("context", ["prompts", "context", "context_inspect", "compaction", "instructions", "repo_pulse", "time_context", "soul", "intelligent_ui_prompt", "prompt_suggestion"]),
        ("services", ["session_memory", "auto_dream", "recap", "session_title", "file_history", "checkpoints", "automations", "jobs", "goals"]),
        ("security", ["permissions", "approval", "guards", "plan_mode"]),
        ("extensibility", ["plugins", "hooks", "skills", "extensions", "commands", "hot_reload"]),
        ("telemetry", ["resources", "telemetry"]),
    ]
    for domain, mods in checks:
        pkg = importlib.import_module(f"harness.{domain}")
        assert pkg is not None
        for m in mods:
            canonical = importlib.import_module(f"harness.{domain}.{m}")
            alias = importlib.import_module(f"harness.core.{m}")
            assert canonical is alias


@pytest.mark.asyncio
async def test_non_blocking_sync_tools_ripgrep_negation_omission_and_read_cap(tmp_path: pathlib.Path) -> None:
    import asyncio
    import time
    from harness.core.types import ToolCall
    from harness.tools.base import ToolSpec

    # 1. Sync tool runs in threadpool (does not block event loop) AND enforces timeout_seconds
    reg = ToolRegistry()

    def slow_sync() -> str:
        time.sleep(0.4)
        return "done"

    reg.register(ToolSpec(name="slow_sync", fn=slow_sync, description="slow", timeout_seconds=0.1))
    ticks = 0

    async def ticker() -> None:
        nonlocal ticks
        for _ in range(3):
            await asyncio.sleep(0.02)
            ticks += 1

    res, _ = await asyncio.gather(
        reg.execute(ToolCall(id="t1", name="slow_sync", arguments={})),
        ticker(),
    )
    assert ticks >= 2  # Event loop stayed responsive!
    assert res.ok is False and "timed out" in (res.error or "").lower()

    # 2. GrepTool: !negation glob, only_matching (-o), and [Omitted long matching line]
    (tmp_path / "good").mkdir()
    (tmp_path / "ignored_dir").mkdir()
    (tmp_path / "good" / "app.env").write_text("TOKEN=gsk_1234567890abcdef123456\n", encoding="utf-8")
    (tmp_path / "ignored_dir" / "skip.env").write_text("TOKEN=gsk_SKIPME1234567890abcdef\n", encoding="utf-8")
    minified = '{"pad":"' + ("x" * 700) + '","key":"gsk_MINIFIED1234567890"}\n'
    (tmp_path / "good" / "big.json").write_text(minified, encoding="utf-8")

    tools = {t.name: t for t in make_fs_tools(tmp_path)}
    out_neg = tools["grep_text"].fn(pattern="gsk_[A-Za-z0-9]+", glob="!**/ignored_dir/**", output_mode="files_with_matches")
    assert "good/app.env" in out_neg
    assert "ignored_dir" not in out_neg

    out_omit = tools["grep_text"].fn(pattern="gsk_MINIFIED", path=str(tmp_path / "good" / "big.json"), output_mode="content")
    assert "[Omitted long matching line]" in out_omit

    out_only = tools["grep_text"].fn(
        pattern="gsk_[A-Za-z0-9]+",
        path=str(tmp_path / "good" / "big.json"),
        output_mode="content",
        only_matching=True,
    )
    assert "gsk_MINIFIED1234567890" in out_only
    assert "[Omitted" not in out_only

    # 3. GlobTool: hidden files + brace globs
    g_out = tools["glob_files"].fn(pattern="**/*.{env,json}")
    assert "good/app.env" in g_out and "good/big.json" in g_out

    # 4. FileReadTool: 256KB unbounded read guard (explicit slice still works)
    huge = tmp_path / "huge.txt"
    huge.write_text(("line content here\n") * 20_000, encoding="utf-8")  # > 340KB
    err_read = tools["read_file"].fn(path=str(huge))
    assert "exceeds maximum allowed size (256KB)" in err_read
    sliced_read = tools["read_file"].fn(path=str(huge), offset=1, limit=3)
    assert "1: line content here" in sliced_read



