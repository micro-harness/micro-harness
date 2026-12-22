# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: benchmarks/run_benchmarks.py - Comprehensive Phase 1 & Phase 2 live test suite + micro-benchmarks.

"""Comprehensive Phase 1 & Phase 2 live test suite + micro-benchmarks.

Loads `harness/.env` automatically (never prints secrets) and runs both
local complexity benchmarks and live NVIDIA NIM (`qwen/qwen4-35b-a3b`) tests.
"""

from __future__ import annotations

import asyncio
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import time
import tracemalloc
from typing import Any

HARNESS_ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC_DIR = HARNESS_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))


def load_dotenv(path: pathlib.Path) -> None:
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip())


def bench_cold_import() -> dict[str, Any]:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(SRC_DIR)
    cmd = [
        sys.executable,
        "-c",
        (
            "import time, tracemalloc; "
            "tracemalloc.start(); "
            "t0 = time.perf_counter(); "
            "import harness; "
            "dt = (time.perf_counter() - t0) * 1000; "
            "cur, peak = tracemalloc.get_traced_memory(); "
            "print(f'{dt:.2f},{cur/1024:.1f},{peak/1024:.1f}')"
        ),
    ]
    times, curs, peaks = [], [], []
    for _ in range(3):
        out = subprocess.check_output(cmd, env=env, text=True).strip()
        dt, cur, peak = map(float, out.split(","))
        times.append(dt)
        curs.append(cur)
        peaks.append(peak)
    times.sort()
    return {
        "median_ms": round(times[1], 2),
        "min_ms": round(times[0], 2),
        "max_ms": round(times[2], 2),
        "traced_kb": round(curs[1], 1),
        "peak_kb": round(peaks[1], 1),
    }


def bench_catalog() -> dict[str, Any]:
    from harness.providers import catalog

    t0 = time.perf_counter()
    count = catalog.provider_count()
    first_load_ms = (time.perf_counter() - t0) * 1000

    pids = ["openai", "anthropic", "google", "deepseek", "groq", "nvidia", "openrouter", "together", "mistral", "xai"]
    t1 = time.perf_counter()
    for i in range(10_000):
        catalog.get_provider(pids[i % len(pids)])
    lookup_ms = (time.perf_counter() - t1) * 1000
    total_models = sum(len(catalog.get_provider(p).models) for p in catalog.list_providers())  # type: ignore[union-attr]
    size_kb = (SRC_DIR / "harness" / "providers" / "catalog.json").stat().st_size / 1024
    return {
        "providers": count,
        "models": total_models,
        "catalog_kb": round(size_kb, 1),
        "first_load_ms": round(first_load_ms, 2),
        "lookup_10k_ms": round(lookup_ms, 2),
        "lookup_avg_us": round((lookup_ms * 1000) / 10_000, 3),
    }


def bench_memory_and_spill() -> dict[str, Any]:
    from harness.core.types import Message, Role
    from harness.memory import MemoryManager
    from harness.tools.spill import SpillStore

    with tempfile.TemporaryDirectory() as tmp:
        db = pathlib.Path(tmp) / "bench.db"
        mm = MemoryManager(db)
        scope = mm.scope(agent_id="bench", session_id="s1")
        scope.ensure_session()

        # L1 append throughput
        t0 = time.perf_counter()
        for i in range(1_000):
            scope.append_session_message(Message(role=Role.USER, content=f"Turn {i}: benchmark payload text for SQLite WAL."))
        l1_ms = (time.perf_counter() - t0) * 1000

        # L2 episodic insert + FTS5 search
        t1 = time.perf_counter()
        for i in range(500):
            scope.record_episode(
                kind="task",
                summary=f"Implemented subsystem {i} with {'Rust Tokio' if i % 10 == 0 else 'Python asyncio'}",
                outcome=f"Latency {i % 25}ms",
            )
        l2_ins_ms = (time.perf_counter() - t1) * 1000

        t2 = time.perf_counter()
        for _ in range(100):
            hits = mm.search_episodes("Rust Tokio latency", namespaces=(scope.namespace,), limit=6)
        l2_q_ms = (time.perf_counter() - t2) * 1000

        # L3 graph insert + BFS traversal
        eids = []
        for i in range(200):
            eids.append(scope.upsert_entity(f"Node_{i}", entity_type="module", attributes={"idx": i}))
        for i in range(199):
            scope.add_relation(eids[i], "DEPENDS_ON", eids[i + 1])

        t3 = time.perf_counter()
        for _ in range(100):
            facts = mm.traverse_graph("Node_50", namespaces=(scope.namespace,), max_depth=2, max_nodes=12)
        l3_bfs_ms = (time.perf_counter() - t3) * 1000

        # Spill-to-disk for 100 KB tool output
        spill = SpillStore(base_dir=pathlib.Path(tmp) / "spill", threshold_bytes=16_384, preview_chars=1_024)
        big = ("A" * 50_000) + ("Z" * 50_000)
        t4 = time.perf_counter()
        preview, ref, truncated = spill.maybe_spill(big, label="bench_big")
        spill_ms = (time.perf_counter() - t4) * 1000

        mm.close()
        return {
            "l1_1000_appends_ms": round(l1_ms, 1),
            "l1_per_append_ms": round(l1_ms / 1000, 3),
            "l2_500_inserts_ms": round(l2_ins_ms, 1),
            "l2_fts_avg_ms": round(l2_q_ms / 100, 3),
            "l2_fts_hits": len(hits),
            "l3_bfs_avg_ms": round(l3_bfs_ms / 100, 3),
            "l3_bfs_facts": len(facts),
            "spill_100kb_ms": round(spill_ms, 2),
            "spill_preview_bytes": len(preview.encode("utf-8")),
            "spill_truncated": truncated,
            "spill_has_ref": ref is not None,
        }


async def run_live_tests(model_spec: str) -> dict[str, Any]:
    from harness import Agent, Runtime, tool
    from harness.core.types import RunStatus
    from harness.streaming import SSEServer, parse_sse_block

    results: dict[str, Any] = {}

    # Live Test A: Streaming + live token usage + TTFT
    rt_a = Runtime()
    agent_a = Agent(id="live-a", model=model_spec, instructions="Reply concisely.")
    t0 = time.perf_counter()
    ttft_ms = None
    think_chunks = 0
    token_chunks = 0
    usage = {}
    output = ""
    sid_a = ""
    async for ev in rt_a.stream(agent_a, "Define 'event loop' in exactly one sentence."):
        sid_a = ev.session_id
        if ev.type == "thinking.delta":
            think_chunks += 1
            if ttft_ms is None:
                ttft_ms = (time.perf_counter() - t0) * 1000
        elif ev.type == "token.delta":
            token_chunks += 1
            if ttft_ms is None:
                ttft_ms = (time.perf_counter() - t0) * 1000
        elif ev.type == "run.end":
            usage = ev.data.get("usage", {})
            output = ev.data.get("output", "")
    total_ms = (time.perf_counter() - t0) * 1000
    rt_a.close()
    results["test_a_streaming_usage"] = {
        "session_id": sid_a,
        "ttft_ms": round(ttft_ms or 0.0, 1),
        "total_ms": round(total_ms, 1),
        "thinking_chunks": think_chunks,
        "token_chunks": token_chunks,
        "usage": usage,
        "output": output[:200],
        "ok": bool(output),
    }

    # Live Test B: Real tool calling + waterfall hook + spill-to-disk
    hook_hits = []

    @tool
    def lookup_metric(metric: str) -> str:
        """Return a metric value plus bulky log lines to trigger spill."""
        if metric == "latency":
            return "METRIC_VALUE: 8.99ms\n" + ("noise_log_line=ok\n" * 60) + "END_STATUS: HEALTHY"
        return "UNKNOWN"

    with tempfile.TemporaryDirectory() as tmp:
        rt_b = Runtime(storage=pathlib.Path(tmp) / "rt_b", spill_threshold_bytes=256)

        async def audit_tool(call, nxt):
            hook_hits.append(call.name)
            return await nxt(call)

        dispose = rt_b.plugins.hook("tools/execute", audit_tool)
        agent_b = Agent(
            id="live-b",
            model=model_spec,
            instructions="Always call lookup_metric when asked about metrics, then report the exact METRIC_VALUE and END_STATUS.",
            tools=(lookup_metric,),
        )
        t0 = time.perf_counter()
        res_b = await rt_b.run(agent_b, "What is the current latency metric?")
        dt_b = (time.perf_counter() - t0) * 1000
        dispose()
        tool_msgs = [m for m in res_b.messages if m.name == "lookup_metric"]
        spilled = bool(tool_msgs and "spill://" in tool_msgs[0].content)
        rt_b.close()
        results["test_b_tool_hook_spill"] = {
            "session_id": res_b.session_id,
            "status": str(res_b.status),
            "steps": res_b.steps,
            "elapsed_ms": round(dt_b, 1),
            "hook_hits": hook_hits,
            "spilled": spilled,
            "usage": res_b.usage.to_dict(),
            "output": res_b.output[:240],
            "ok": res_b.status == RunStatus.COMPLETED and bool(hook_hits) and spilled,
        }

    # Live Test C: Cross-session memory recall + export -> fresh Runtime import
    with tempfile.TemporaryDirectory() as tmp:
        d1 = pathlib.Path(tmp) / "rt_c1"
        exp_dir = pathlib.Path(tmp) / "export_c"
        d3 = pathlib.Path(tmp) / "rt_c3"
        agent_c = Agent(
            id="mem-agent",
            model=model_spec,
            instructions="Use the Recalled Memory section when answering user questions. Be very brief.",
        )

        rt_c1 = Runtime(storage=d1)
        sc1 = rt_c1.memory.scope(agent_id="mem-agent", session_id="s1")
        e_proj = sc1.upsert_entity("ProjectOrion", entity_type="project", attributes={"codename": "ORION-42", "language": "Rust"})
        e_db = sc1.upsert_entity("OrionDB", entity_type="database", attributes={"engine": "SQLite-FTS5"})
        sc1.add_relation(e_proj, "USES", e_db)
        sc1.record_episode(kind="decision", summary="ProjectOrion selected OrionDB with SQLite-FTS5", outcome="ORION-42 approved")
        rt_c1.memory.export(exp_dir)
        rt_c1.close()

        # Brand new Runtime #3 imports exported memory
        rt_c3 = Runtime(storage=d3)
        counts = rt_c3.memory.import_from(exp_dir)
        t0 = time.perf_counter()
        res_c = await rt_c3.run(agent_c, "What is ProjectOrion's codename and database engine?", session_id="s_recalled")
        dt_c = (time.perf_counter() - t0) * 1000
        # Verify namespace isolation too
        other_ctx, other_stats = rt_c3.memory.scope(agent_id="intruder", session_id="s_x").build_context("ProjectOrion")
        rt_c3.close()
        results["test_c_memory_portability_recall"] = {
            "session_id": res_c.session_id,
            "imported_counts": counts,
            "elapsed_ms": round(dt_c, 1),
            "usage": res_c.usage.to_dict(),
            "output": res_c.output[:240],
            "recalled_codename": "ORION-42" in res_c.output,
            "isolation_blocked": other_ctx == "" and other_stats["episodes"] == 0,
            "ok": res_c.status == RunStatus.COMPLETED and ("ORION-42" in res_c.output) and (other_ctx == ""),
        }

    # Live Test D: Live SSEServer TCP streaming with real NVIDIA model
    rt_d = Runtime()
    agent_d = Agent(id="sse-live", model=model_spec, instructions="Reply in under 8 words.")
    server = SSEServer(rt_d, port=0, default_agent=agent_d)
    host, port = await server.start()
    try:
        reader, writer = await asyncio.open_connection(host, port)
        payload = json.dumps({"prompt": "Say hello to the terminal UI."}).encode("utf-8")
        req = (
            f"POST /runs/stream HTTP/1.1\r\n"
            f"Host: {host}:{port}\r\n"
            f"Content-Type: application/json\r\n"
            f"Content-Length: {len(payload)}\r\n"
            "Connection: close\r\n\r\n"
        ).encode("ascii") + payload
        t0 = time.perf_counter()
        writer.write(req)
        await writer.drain()
        raw = await asyncio.wait_for(reader.read(), timeout=60.0)
        dt_d = (time.perf_counter() - t0) * 1000
        writer.close()
        await writer.wait_closed()
        _, body_txt = raw.decode("utf-8").split("\r\n\r\n", 1)
        events = [p for b in body_txt.split("\n\n") if b.strip() and (p := parse_sse_block(b))]
        ev_names = [e["event"] for e in events]
        end_ev = next((e for e in events if e["event"] == "run.end"), None)
        sid_d = end_ev["data"]["session_id"] if end_ev else ""
        ids = [e["id"] for e in events if e["id"] is not None]
        replayed = rt_d.event_bus.replay_since(ids[0]) if ids else []
        results["test_d_sse_server_live"] = {
            "session_id": sid_d,
            "elapsed_ms": round(dt_d, 1),
            "total_sse_frames": len(events),
            "monotonic_ids": ids == sorted(ids) and len(ids) == len(set(ids)),
            "replayed_count": len(replayed),
            "has_run_end": "run.end" in ev_names,
            "output": end_ev["data"]["data"]["output"] if end_ev else "",
            "usage": end_ev["data"]["data"]["usage"] if end_ev else {},
            "ok": "run.end" in ev_names and ids == sorted(ids),
        }
    finally:
        await server.stop()
        rt_d.close()

    return results


async def main() -> None:
    load_dotenv(HARNESS_ROOT / ".env")
    out: dict[str, Any] = {
        "python": sys.version.split()[0],
        "cold_import": bench_cold_import(),
        "catalog": bench_catalog(),
        "memory_and_spill": bench_memory_and_spill(),
    }
    if os.environ.get("NVIDIA_API_KEY"):
        out["live_nvidia_qwen4"] = await run_live_tests("nvidia:qwen/qwen4-35b-a3b")
    else:
        out["live_nvidia_qwen4"] = {"skipped": "NVIDIA_API_KEY not set"}
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
