# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: benchmarks/live_delegation_test.py - Live end-to-end test of async fork/join subagent delegation on NVIDIA NIM.

"""Live end-to-end test of async fork/join subagent delegation on NVIDIA NIM.

The parent agent (`nvidia:qwen/qwen4-35b-a3b`):
1. Calls `spawn_subagent` (NON-BLOCKING) to analyze `src/harness/core/resources.py` via a real child agent.
2. While the subagent is running in parallel, the parent reads `benchmarks/baseline.json` itself (`read_baseline_summary`).
3. Calls `wait_for_subagent(task_id)` to wait for the real subagent to finish.
4. Combines BOTH outputs into a single final answer that depends on both tasks.

Run:
    $env:PYTHONPATH="src"
    python benchmarks/live_delegation_test.py
"""

from __future__ import annotations

import asyncio
import json
import os
import pathlib
import sys
import time

HARNESS_ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC_DIR = HARNESS_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from harness import Agent, Runtime, tool  # noqa: E402
from harness.core.credentials import _read_dotenv  # noqa: E402
from harness.swarm import SubagentDelegator  # noqa: E402


async def main() -> None:
    for k, v in _read_dotenv(HARNESS_ROOT / ".env").items():
        os.environ.setdefault(k, v)
    if not os.environ.get("NVIDIA_API_KEY"):
        raise SystemExit("NVIDIA_API_KEY not set in micro-harness/.env")

    model = "nvidia:qwen/qwen4-35b-a3b"
    rt = Runtime()
    t0 = time.perf_counter()
    timeline: list[tuple[float, str, str]] = []

    def log(who: str, msg: str) -> None:
        dt = (time.perf_counter() - t0) * 1000.0
        timeline.append((dt, who, msg))
        print(f"[{dt:7.1f} ms] [{who:9s}] {msg}", flush=True)

    # Subscribe to live events so we see the exact concurrency interleaving
    def _on_ev(ev) -> None:
        if ev.type in ("subagent.spawned", "subagent.completed", "subagent.waited"):
            log("EVENT", f"{ev.type} {json.dumps(ev.data)}")
        elif ev.type == "tool.call":
            log(ev.agent_id[:9], f"tool.call {ev.data.get('name')} args={json.dumps(ev.data.get('args'))[:100]}")
        elif ev.type == "tool.result":
            log(ev.agent_id[:9], f"tool.result {ev.data.get('name')} ok={ev.data.get('ok')} len={len(str(ev.data.get('content','')))}")

    unsub = rt.event_bus.subscribe(_on_ev)

    @tool
    def read_baseline_summary() -> str:
        """Read benchmarks/baseline.json and return key baseline numbers."""
        data = json.loads((HARNESS_ROOT / "benchmarks" / "baseline.json").read_text(encoding="utf-8"))
        m = data["metrics"]
        return json.dumps(
            {
                "cold_import_ms": m["cold_import"]["wall_ms"],
                "l1_1000_appends_ms": m["memory.l1_1000_appends"]["wall_ms"],
                "l1_1000_batched_ms": m.get("memory.l1_1000_batched", {}).get("wall_ms"),
                "mock_100_turns_ms": m["runtime.mock_100_turns"]["wall_ms"],
                "mock_100_turns_py_peak_kb": m["runtime.mock_100_turns"]["py_peak_kb"],
            }
        )

    @tool
    def inspect_resources_source() -> str:
        """Return a concise slice of src/harness/core/resources.py for the subagent to analyze."""
        src = (SRC_DIR / "harness" / "core" / "resources.py").read_text(encoding="utf-8")
        return src[:4500]

    delegator = SubagentDelegator(
        rt,
        default_model=model,
        max_concurrency=4,
        child_tools=(inspect_resources_source,),
    )

    parent = Agent(
        id="parent",
        model=model,
        instructions=(
            "You are a lead engineering agent. You have non-blocking delegation tools:\n"
            "- spawn_subagent(task, role, label): launches a real subagent in the background and returns task_id immediately.\n"
            "- read_baseline_summary(): reads our baseline benchmark metrics.\n"
            "- wait_for_subagent(task_id): waits for the subagent to finish and returns its result.\n"
            "STRICT ORDER:\n"
            "1. FIRST call spawn_subagent(...) to analyze what metrics resources.py tracks (instruct it to call inspect_resources_source).\n"
            "2. BEFORE calling wait_for_subagent, call read_baseline_summary() yourself so both tasks run in parallel.\n"
            "3. THEN call wait_for_subagent(task_id) to get the subagent's report.\n"
            "4. Finally, write a concise synthesis (no emojis, no em dashes) combining the exact baseline numbers with the exact metrics tracked by resources.py."
        ),
        tools=(*delegator.tools(), read_baseline_summary),
    )

    prompt = (
        "Delegate a subagent to inspect resources.py and list the exact Windows/POSIX metrics it collects. "
        "While it works, read our latest baseline benchmark summary yourself. "
        "Then wait for the subagent to complete and combine both into one concise report."
    )

    log("SYSTEM", f"Starting live delegation test on {model}")
    res = await rt.run(parent, prompt, session_id="sess_live_delegation")
    unsub()

    print("\n=== DELEGATION HANDLES ===")
    for h in delegator.handles.values():
        print(json.dumps(h.to_dict(), indent=2))

    print("\n=== PARENT FINAL OUTPUT ===")
    print(res.output)
    print(f"\nstatus={res.status} steps={res.steps} error={res.error!r} usage={res.usage.to_dict()}")
    rt.close()


if __name__ == "__main__":
    asyncio.run(main())
