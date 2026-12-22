# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: benchmarks/resource_bench.py - Reproducible resource benchmark suite with baseline save & regression comparison.

"""Reproducible resource benchmark suite with baseline save & regression comparison.

Examples:
    # Run and print summary + markdown
    python micro-harness/benchmarks/resource_bench.py --markdown

    # Save a baseline snapshot
    python micro-harness/benchmarks/resource_bench.py --save micro-harness/benchmarks/baseline.json

    # Compare current code against the saved baseline
    python micro-harness/benchmarks/resource_bench.py --compare micro-harness/benchmarks/baseline.json

    # Include a live NVIDIA NIM run (uses micro-harness/.env)
    python micro-harness/benchmarks/resource_bench.py --live --save micro-harness/benchmarks/baseline.json
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import pathlib
import platform
import subprocess
import sys
import tempfile
from typing import Any

HARNESS_ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC_DIR = HARNESS_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from harness.core.resources import ResourceRecorder, sample_process_resources  # noqa: E402


def _load_dotenv(path: pathlib.Path) -> None:
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip())


def _bench_cold_import() -> dict[str, Any]:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(SRC_DIR)
    code = (
        "import json, time, tracemalloc; "
        "t_cpu0 = time.process_time(); "
        "tracemalloc.start(); "
        "t0 = time.perf_counter(); "
        "import harness; "
        "wall = (time.perf_counter() - t0) * 1000; "
        "cpu = (time.process_time() - t_cpu0) * 1000; "
        "py_cur, py_peak = tracemalloc.get_traced_memory(); "
        "from harness.core.resources import sample_process_resources; "
        "s1 = sample_process_resources(include_tracemalloc=False); "
        "print(json.dumps({"
        "'wall_ms': round(wall, 2), "
        "'cpu_ms': round(max(0.0, cpu), 2), "
        "'rss_kb': round(s1.rss_kb, 1), "
        "'rss_delta_kb': 0.0, "
        "'peak_rss_kb': round(s1.peak_rss_kb, 1), "
        "'py_traced_kb': round(py_cur/1024, 1), "
        "'py_peak_kb': round(py_peak/1024, 1)"
        "}))"
    )
    runs = []
    for _ in range(3):
        out = subprocess.check_output([sys.executable, "-c", code], env=env, text=True).strip()
        runs.append(json.loads(out))
    runs.sort(key=lambda r: r["wall_ms"])
    return runs[1]  # median by wall_ms


async def _run_suite(include_live: bool) -> dict[str, Any]:
    rec = ResourceRecorder(track_python_alloc=True)

    # 1. Cold import in isolated subprocess
    cold = _bench_cold_import()

    # 2. Provider catalog load & 10k lookups
    with rec.span("catalog.load_10k_lookups"):
        from harness.providers import catalog

        _ = catalog.provider_count()
        pids = ["openai", "anthropic", "google", "deepseek", "groq", "nvidia", "openrouter", "together"]
        for i in range(10_000):
            catalog.get_provider(pids[i % len(pids)])

    # 3. Memory Engine (SQLite WAL + FTS5 + Graph) & Spill
    from harness.core.types import Message, Role
    from harness.memory import MemoryManager
    from harness.tools.spill import SpillStore

    with tempfile.TemporaryDirectory() as tmp:
        mm = MemoryManager(pathlib.Path(tmp) / "bench.db")
        scope = mm.scope(agent_id="bench", session_id="s1")
        scope.ensure_session()

        with rec.span("memory.l1_1000_appends"):
            for i in range(1_000):
                scope.append_session_message(Message(role=Role.USER, content=f"Turn {i}: benchmark payload text."))

        with rec.span("memory.l1_1000_batched"):
            with mm.batch():
                for i in range(1_000):
                    scope.append_session_message(Message(role=Role.USER, content=f"Turn {i}: batched payload text."))

        with rec.span("memory.l2_500_inserts"):
            for i in range(500):
                scope.record_episode(
                    kind="task",
                    summary=f"Implemented module {i} using {'Rust Tokio' if i % 10 == 0 else 'Python asyncio'}",
                    outcome=f"ok {i}ms",
                )

        with rec.span("memory.l2_100_fts_queries"):
            for _ in range(100):
                mm.search_episodes("Rust Tokio", namespaces=(scope.namespace,), limit=6)

        eids = [scope.upsert_entity(f"Node_{i}", entity_type="module", attributes={"idx": i}) for i in range(200)]
        for i in range(199):
            scope.add_relation(eids[i], "DEPENDS_ON", eids[i + 1])

        with rec.span("memory.l3_100_bfs_queries"):
            for _ in range(100):
                mm.traverse_graph("Node_50", namespaces=(scope.namespace,), max_depth=2, max_nodes=12)

        spill = SpillStore(base_dir=pathlib.Path(tmp) / "spill", threshold_bytes=16_384, preview_chars=1_024)
        big = ("A" * 50_000) + ("Z" * 50_000)
        with rec.span("tools.spill_100kb"):
            spill.maybe_spill(big, label="bench_big")
        mm.close()

    # 4. Swarm logical agent registry (2,000 agents)
    from harness.swarm.registry import LogicalAgentRegistry

    with rec.span("swarm.spawn_2000_agents"):
        reg = LogicalAgentRegistry(recent_cap=200)
        for i in range(2_000):
            reg.spawn(agent_id=f"w_{i}", role="worker", parent_id=None)

    # 5. ReAct loop throughput with MockProvider (100 turns)
    from harness import Agent, Runtime
    from harness.providers.mock import MockProvider

    mock = MockProvider()
    with tempfile.TemporaryDirectory() as tmp:
        rt = Runtime(storage=pathlib.Path(tmp) / "rt")
        agent = Agent(id="bench-agent", model=mock, instructions="Reply briefly.")
        unsub = rec.attach(rt.event_bus)
        with rec.span("runtime.mock_100_turns"):
            for i in range(100):
                await rt.run(agent, f"ping {i}", session_id="s_bench")
        unsub()
        rt.close()

    # 6. Optional live provider benchmark
    if include_live and os.environ.get("NVIDIA_API_KEY"):
        rt_live = Runtime()
        agent_live = Agent(id="live-bench", model="nvidia:qwen/qwen4-35b-a3b", instructions="Reply in one concise sentence.")
        unsub_live = rec.attach(rt_live.event_bus)
        await rt_live.run(agent_live, "Explain why measuring RSS and TTFT matters.")
        unsub_live()
        rt_live.close()

    # Keep only benchmark span rows + live run row in compact metrics map
    metrics: dict[str, dict[str, float]] = {"cold_import": cold}
    for r in rec.records:
        if r.name == "agent.run" and r.run_id and r.meta.get("skip"):
            continue
        if r.name not in metrics:
            metrics[r.name] = {
                "wall_ms": round(r.wall_ms, 2),
                "cpu_ms": round(r.cpu_ms, 2),
                "rss_kb": round(r.rss_kb, 1),
                "rss_delta_kb": round(r.rss_delta_kb, 1),
                "peak_rss_kb": round(r.peak_rss_kb, 1),
                "py_peak_kb": round(r.py_peak_kb, 1),
                "ttft_ms": round(r.ttft_ms, 2),
                "tokens_per_sec": round(r.tokens_per_sec, 2),
            }

    return {
        "env": {
            "python": sys.version.split()[0],
            "platform": platform.platform(),
            "pid": os.getpid(),
        },
        "cold_import": cold,
        "metrics": metrics,
        "summary": rec.summary(),
        "markdown": _build_markdown(cold, metrics),
        "process_end": sample_process_resources().to_dict(),
    }


def _build_markdown(cold: dict[str, Any], metrics: dict[str, dict[str, float]]) -> str:
    lines = [
        "| Benchmark | Wall (ms) | CPU (ms) | RSS (KB) | RSS Δ (KB) | Peak Py (KB) | TTFT (ms) | Tok/s |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for name, m in metrics.items():
        if name == "cold_import":
            m = cold
        lines.append(
            f"| `{name}` | {m.get('wall_ms', 0):.2f} | {m.get('cpu_ms', 0):.2f} | "
            f"{m.get('rss_kb', 0):.1f} | {m.get('rss_delta_kb', 0):+.1f} | "
            f"{m.get('py_peak_kb', 0):.1f} | {m.get('ttft_ms', 0):.1f} | {m.get('tokens_per_sec', 0):.1f} |"
        )
    return "\n".join(lines)


def _compare(current: dict[str, Any], baseline: dict[str, Any], threshold_pct: float = 10.0) -> tuple[str, int]:
    cur_m = current.get("metrics", {})
    base_m = baseline.get("metrics", {})
    lines = [
        f"Comparing against baseline (regression threshold: > +{threshold_pct:.0f}%)",
        "",
        "| Benchmark | Wall ms (base -> cur) | Wall Δ% | Peak Py KB (base -> cur) | Py Δ% | Status |",
        "|---|---|---:|---|---:|---|",
    ]
    regressions = 0
    for name in sorted(set(cur_m) | set(base_m)):
        c = cur_m.get(name)
        b = base_m.get(name)
        if not c or not b:
            lines.append(f"| `{name}` | n/a | n/a | n/a | n/a | NEW/MISSING |")
            continue
        bw, cw = float(b.get("wall_ms", 0)), float(c.get("wall_ms", 0))
        bp, cp = float(b.get("py_peak_kb", 0)), float(c.get("py_peak_kb", 0))
        wd = ((cw - bw) / bw * 100.0) if bw > 0 else 0.0
        pd = ((cp - bp) / bp * 100.0) if bp > 0 else 0.0
        status = "OK"
        if (bw >= 5.0 and wd > threshold_pct) or (bp >= 50.0 and pd > threshold_pct):
            status = "REGRESSION"
            regressions += 1
        elif wd < -threshold_pct or pd < -threshold_pct:
            status = "FASTER"
        lines.append(f"| `{name}` | {bw:.2f} -> {cw:.2f} | {wd:+.1f}% | {bp:.1f} -> {cp:.1f} | {pd:+.1f}% | {status} |")
    return "\n".join(lines), regressions


def main() -> int:
    parser = argparse.ArgumentParser(description="micro-harness resource benchmark & baseline comparator")
    parser.add_argument("--save", type=pathlib.Path, help="Save benchmark JSON snapshot to this path")
    parser.add_argument("--compare", type=pathlib.Path, help="Compare against a previously saved baseline JSON")
    parser.add_argument("--markdown", action="store_true", help="Print Markdown table")
    parser.add_argument("--live", action="store_true", help="Also run a live NVIDIA NIM prompt if NVIDIA_API_KEY is set")
    parser.add_argument("--threshold", type=float, default=10.0, help="Regression threshold percentage (default: 10)")
    args = parser.parse_args()

    _load_dotenv(HARNESS_ROOT / ".env")
    result = asyncio.run(_run_suite(include_live=args.live))

    if args.save:
        args.save.parent.mkdir(parents=True, exist_ok=True)
        args.save.write_text(json.dumps(result, indent=2), encoding="utf-8")
        print(f"Saved baseline to {args.save}")

    if args.markdown or not args.compare:
        print(result["markdown"])

    if args.compare:
        baseline = json.loads(args.compare.read_text(encoding="utf-8"))
        report, regressions = _compare(result, baseline, threshold_pct=args.threshold)
        print()
        print(report)
        if regressions > 0:
            print(f"\nDetected {regressions} regression(s) above +{args.threshold:.0f}%.")
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
