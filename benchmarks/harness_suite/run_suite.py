# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: benchmarks/harness_suite/run_suite.py - Reproducible cross-harness benchmark runner.

"""Reproducible cross-harness benchmark runner for microharness, OpenCode, Claude Code, Codex, and Antigravity.

Usage examples:
  # 1. Verify all tasks fail before any agent runs (fixture sanity check)
  PYTHONPATH=src python benchmarks/harness_suite/run_suite.py --dry-run

  # 2. Benchmark microharness against any model in the catalog
  PYTHONPATH=src python benchmarks/harness_suite/run_suite.py \
      --harness microharness --model nvidia:nvidia/nemotron-3.5-lightning-30b-a3b \
      --runs 1 --output results_microharness.json --markdown results_microharness.md

  # 3. Benchmark any external CLI harness on the exact same isolated workspaces
  python benchmarks/harness_suite/run_suite.py \
      --harness cmd --name opencode \
      --cmd 'opencode run "{prompt}"' \
      --output results_opencode.json --markdown results_opencode.md
"""

from __future__ import annotations

import argparse
import asyncio
import json
import pathlib
import shlex
import subprocess
import sys
import tempfile
import time
from typing import Any

HERE = pathlib.Path(__file__).resolve().parent
TASKS_PATH = HERE / "tasks.json"


def _write_fixture(workspace: pathlib.Path, files: dict[str, str]) -> None:
    for rel, content in files.items():
        dst = workspace / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(content, encoding="utf-8")


def _run_verifier(workspace: pathlib.Path, cmd: list[str], timeout: float = 30.0) -> tuple[bool, str]:
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(workspace),
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        out = (proc.stdout + "\n" + proc.stderr).strip()[:600]
        return proc.returncode == 0, out
    except subprocess.TimeoutExpired:
        return False, "verifier timed out"
    except Exception as exc:
        return False, str(exc)


async def _run_microharness_task(
    task: dict[str, Any],
    workspace: pathlib.Path,
    *,
    model: str,
    timeout: float,
) -> dict[str, Any]:
    from harness.core.agent import Agent
    from harness.core.prompts import DEFAULT_SYSTEM_PROMPT
    from harness.core.resources import sample_process_resources as sample_process
    from harness.core.runtime import Runtime
    from harness.core.soul import compose_system_prompt, load_soul

    rt = Runtime(
        storage=None,
        workspace_root=workspace,
        permission_mode="full-access",
        enable_coding_tools=True,
        enable_todo=False,
        enable_web_tools=False,
        enable_goal_tools=False,
        enable_delegation=False,
        enable_extensions=False,
        enable_hot_reload=False,
        enable_adaptation=False,
        enable_automations=False,
        repeat_guard=True,
    )
    agent = Agent(id="bench", model=model, instructions=compose_system_prompt(DEFAULT_SYSTEM_PROMPT, load_soul()))
    rss_start = sample_process().rss_kb
    rss_peak = rss_start
    tool_calls = 0
    input_tokens = 0
    output_tokens = 0
    cached_tokens = 0

    def _on_ev(ev: Any) -> None:
        nonlocal tool_calls, rss_peak
        if getattr(ev, "type", "") == "tool.call":
            tool_calls += 1
            cur = sample_process().peak_rss_kb
            if cur > rss_peak:
                rss_peak = cur

    unsub = rt.event_bus.subscribe(_on_ev)
    t0 = time.monotonic()
    sid = f"bench_{task['id']}"
    try:
        res1 = await asyncio.wait_for(rt.run(agent, task["prompt"], session_id=sid), timeout=timeout)
        input_tokens += res1.usage.input_tokens
        output_tokens += res1.usage.output_tokens
        cached_tokens += res1.usage.cached_tokens
        if task.get("followup_prompt"):
            res2 = await asyncio.wait_for(rt.run(agent, task["followup_prompt"], session_id=sid), timeout=timeout)
            input_tokens += res2.usage.input_tokens
            output_tokens += res2.usage.output_tokens
            cached_tokens += res2.usage.cached_tokens
    except asyncio.TimeoutError:
        pass
    finally:
        unsub()
        rt.close()

    wall_s = round(time.monotonic() - t0, 2)
    rss_end = sample_process().peak_rss_kb
    rss_peak = max(rss_peak, rss_end)
    return {
        "wall_time_s": wall_s,
        "tool_calls": tool_calls,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "cached_tokens": cached_tokens,
        "rss_mib": round(rss_peak / 1024.0, 2) if rss_peak else 0.0,
    }


def _run_cmd_task(task: dict[str, Any], workspace: pathlib.Path, *, cmd_template: str, timeout: float) -> dict[str, Any]:
    t0 = time.monotonic()
    prompts = [task["prompt"]]
    if task.get("followup_prompt"):
        prompts.append(task["followup_prompt"])
    for p in prompts:
        rendered = cmd_template.replace("{workspace}", str(workspace)).replace("{prompt}", p)
        try:
            subprocess.run(
                shlex.split(rendered, posix=(sys.platform != "win32")),
                cwd=str(workspace),
                timeout=timeout,
                check=False,
            )
        except subprocess.TimeoutExpired:
            break
    return {
        "wall_time_s": round(time.monotonic() - t0, 2),
        "tool_calls": None,
        "input_tokens": None,
        "output_tokens": None,
        "cached_tokens": None,
        "rss_mib": None,
    }


def _render_markdown(report: dict[str, Any]) -> str:
    lines = [
        f"# Harness Benchmark Results - {report['harness_name']}",
        "",
        f"- Model: `{report['model'] or 'harness-default'}`",
        f"- Tasks: `{report['summary']['total_tasks']}` | Runs per task: `{report['runs_per_task']}`",
        f"- Pass rate: **`{report['summary']['passed']}/{report['summary']['total_runs']} ({report['summary']['pass_rate_pct']}%)`**",
        f"- Mean wall time: `{report['summary']['mean_wall_time_s']}s`",
        "",
        "| Task | Category | Pass | Wall (s) | Tool Calls | In Tok | Out Tok | Peak RSS (MiB) |",
        "| :--- | :--- | :---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for r in report["results"]:
        lines.append(
            f"| `{r['task_id']}` | {r['category']} | {'PASS' if r['passed'] else 'FAIL'} "
            f"| {r['wall_time_s']} | {r['tool_calls'] if r['tool_calls'] is not None else '-'} "
            f"| {r['input_tokens'] if r['input_tokens'] is not None else '-'} "
            f"| {r['output_tokens'] if r['output_tokens'] is not None else '-'} "
            f"| {r['rss_mib'] if r['rss_mib'] is not None else '-'} |"
        )
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Cross-harness benchmark suite runner")
    parser.add_argument("--harness", choices=["microharness", "cmd"], default="microharness")
    parser.add_argument("--name", default=None, help="Display name for report (defaults to --harness)")
    parser.add_argument("--model", default="nvidia:nvidia/nemotron-3.5-lightning-30b-a3b")
    parser.add_argument("--cmd", default="", help="Command template for --harness cmd (supports {workspace}, {prompt})")
    parser.add_argument("--tasks", default="", help="Comma-separated task IDs filter")
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--timeout", type=float, default=120.0)
    parser.add_argument("--dry-run", action="store_true", help="Verify fixtures fail cleanly before any agent runs")
    parser.add_argument("--output", default="")
    parser.add_argument("--markdown", default="")
    args = parser.parse_args()

    suite = json.loads(TASKS_PATH.read_text(encoding="utf-8"))
    tasks = suite["tasks"]
    if args.tasks.strip():
        wanted = {t.strip() for t in args.tasks.split(",") if t.strip()}
        tasks = [t for t in tasks if t["id"] in wanted]

    if args.dry_run:
        ok_all = True
        for t in tasks:
            with tempfile.TemporaryDirectory(prefix=f"bench_dry_{t['id']}_") as td:
                ws = pathlib.Path(td)
                _write_fixture(ws, t["files"])
                passed, _ = _run_verifier(ws, t["verify"])
                status = "UNEXPECTED_PASS" if passed else "OK (fails as expected)"
                if passed:
                    ok_all = False
                print(f"[dry-run] {t['id']}: {status}")
        return 0 if ok_all else 1

    if args.harness == "cmd" and not args.cmd.strip():
        raise SystemExit("--cmd is required when --harness cmd is used")

    results: list[dict[str, Any]] = []
    for t in tasks:
        for run_idx in range(1, max(1, args.runs) + 1):
            with tempfile.TemporaryDirectory(prefix=f"bench_{t['id']}_") as td:
                ws = pathlib.Path(td)
                _write_fixture(ws, t["files"])
                if args.harness == "microharness":
                    metrics = asyncio.run(_run_microharness_task(t, ws, model=args.model, timeout=args.timeout))
                else:
                    metrics = _run_cmd_task(t, ws, cmd_template=args.cmd, timeout=args.timeout)
                passed, verify_out = _run_verifier(ws, t["verify"])
                row = {
                    "task_id": t["id"],
                    "category": t["category"],
                    "run": run_idx,
                    "passed": passed,
                    **metrics,
                    "verify_tail": verify_out,
                }
                results.append(row)
                print(f"[{ 'PASS' if passed else 'FAIL' }] {t['id']} run={run_idx} wall={row['wall_time_s']}s tools={row['tool_calls']} in={row['input_tokens']}")

    total_runs = len(results)
    passed_count = sum(1 for r in results if r["passed"])
    mean_wall = round(sum(r["wall_time_s"] for r in results) / max(1, total_runs), 2)
    report = {
        "suite": suite["suite"],
        "harness_name": args.name or args.harness,
        "model": args.model if args.harness == "microharness" else "",
        "runs_per_task": max(1, args.runs),
        "summary": {
            "total_tasks": len(tasks),
            "total_runs": total_runs,
            "passed": passed_count,
            "pass_rate_pct": round((passed_count / max(1, total_runs)) * 100.0, 1),
            "mean_wall_time_s": mean_wall,
        },
        "results": results,
    }

    md = _render_markdown(report)
    print("\n" + md)
    if args.output:
        pathlib.Path(args.output).write_text(json.dumps(report, indent=2), encoding="utf-8")
    if args.markdown:
        pathlib.Path(args.markdown).write_text(md, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
