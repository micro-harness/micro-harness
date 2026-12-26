<p align="center">
  <img src="assets/logo.svg" alt="Micro Harness v0.3.0" width="560" />
</p>

# microharness v0.3.0 - Developer Preview

> **WARNING - Developer Preview (Breaking Changes Possible):** `microharness` (`v0.3.0`) is an active release focused on the **zero-dependency Python agent runtime** and **zero-dependency TypeScript TUI**. Public Python APIs, REST/SSE event schemas, SQLite storage layout, tool signatures, and CLI flags may evolve before `v1.0.0`.

Ultra-lightweight, zero-dependency Python agent runtime by **TrixSec** with 225+ built-in providers, grounded non-hallucinating `MEMORY.md`, deferred `tool_search`, headless CDP browser automation, blocking `ask_user` prompts, non-blocking swarm delegation with live steering, idle session recaps, per-model effort tiers, Mirage image perception, SSE/REST streaming, and a zero-dependency TypeScript TUI.

[![Python](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/)
[![Dependencies](https://img.shields.io/badge/runtime%20deps-0-brightgreen.svg)](#minimum-and-peak-system-requirements)
[![Version: v0.3.0](https://img.shields.io/badge/version-v0.3.0-purple.svg)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-yellow.svg)](LICENSE)
[![Stars](https://img.shields.io/github/stars/micro-harness/micro-harness?style=social)](https://github.com/micro-harness/micro-harness)
[![Views](https://hits.sh/github.com/micro-harness/micro-harness.svg?label=views&color=555555)](https://hits.sh/github.com/micro-harness/micro-harness/)

---

## Highlights

- **Zero required dependencies**: Pure Python stdlib core (`dependencies = []`). Node.js `22+` optional for the zero-`node_modules` TypeScript TUI.
- **225 built-in providers / 1,708 models**: Lazy `O(1)` catalog loader with OpenAI-compatible, native Anthropic (3-breakpoint ephemeral prompt caching), and native Google transports, plus per-model reasoning effort tiers (`off`, `low`, `medium`, `high`, `xhigh`, `max`).
- **Deferred tool discovery (`tool_search`)**: Core file, shell, search, and interaction tools load immediately while 18+ extended tools (`web_fetch`, `web_search`, `browser`, `lsp_*`, `task_*`, `team_*`, `send_message`, `monitor`, `config_manage`, `schedule_wakeup`, MCP resources, etc.) stay deferred until requested—keeping Turn 1 context lean.
- **Grounded, non-hallucinating `MEMORY.md` (v0.3.0)**: Dual-scope (`global` + `workspace`) typed Markdown notes (`user`, `feedback`, `project`, `reference`) with staleness tagging, bounded truncation, and zero speculative user-profile hallucination.
- **Zero-dependency headless browser (`browser`)**: Built-in Chrome/Edge CDP driver with `@e1` accessibility snapshot refs, `click`, `fill`, `screenshot`, and JS evaluation.
- **Non-blocking swarm delegation + live steering**: Parents spawn child agents asynchronously, keep working in parallel, steer running subagents via `send_message`, and receive `<subagent_completion>` / `<task-notification>` updates automatically.
- **Idle session recaps (`※ recap:`)**: Automatic or `/recap`-triggered concise session summaries (`Goal`, `Current task`, `Next action`) with configurable idle threshold.
- **Open-ended hot-reload**: Modify `SOUL.md`, `personality.yaml`, any `src/harness/**/*.py` module, or drop a plugin into `<storage>/hot_plugins/*.py` (`register_tool`, `register_route`, `plugins.hook`, `event_bus`) with zero server restart.
- **Universal plugin & MCP installer**: Install from any GitHub URL or `skills.sh` across standard manifest (`.claude-plugin/plugin.json`), Codex (`.codex-plugin/plugin.json`), Antigravity (`plugin.json`), or generic `SKILL.md` / `.mcp.json` layouts.
- **Mirage image perception pipeline**: Content-addressed SHA-256 `image_id` SQLite cache with automatic vision routing.
- **High-craft TypeScript TUI**: Chronological `Thought #N` + `●`/`⎿` tool tree with colored diffs, animated spinner + `✻ Baked for Xs`, `! <cmd>` direct shell escape, `Ctrl+O` verbose toggle, `Shift+Tab` mode cycle, `Esc` / double-`Esc` rewind (`/undo`, `/revert`), interactive question selector, and aligned Markdown tables.

---

## Architecture

```mermaid
flowchart TB
    subgraph Clients["Clients & Interfaces"]
        Py["Python SDK"]
        TUI["TypeScript TUI (Zero Deps)"]
        Web["Web UI / SSE Clients"]
    end

    subgraph Server["SSEServer (REST + SSE)"]
        API["16 REST Routes + /events + /runs/stream"]
        CustomRoutes["Hot-Plugged Custom Routes"]
    end

    subgraph Kernel["microharness Execution Kernel"]
        RT["Runtime & Lifecycle"]
        EB["EventBus (seq, replay, durable sink)"]
        PH["PluginHost (agent/pre-step, tools/execute)"]
        Loop["ReAct Execution Loop"]
        Tools["ToolRegistry (20 built-in + custom)"]
    end

    subgraph Subsystems["Modular Subsystems"]
        Mem["Grounded MEMORY.md + SQLite Session Store"]
        Swarm["Swarm & SubagentDelegator (Live Steering)"]
        Mirage["Mirage Image Pipeline (SHA-256 Cache)"]
        Ext["ExtensionManager (Plugins, Skills & MCPs)"]
        Hot["HotReloader (Live Modules, Tools, Routes)"]
        Recap["Idle Session Recap + Hooks + FileHistory"]
        Res["ResourceRecorder (CPU, RSS, Peak Py, TTFT)"]
    end

    subgraph Providers["Model Catalog (225 Providers / 1,708 Models)"]
        OAI["OpenAI-Compat"]
        ANT["Anthropic Native"]
        GGL["Google Native"]
    end

    Py --> RT
    TUI <--> API
    Web <--> API
    API --> RT
    CustomRoutes --> Hot
    RT --> EB
    RT --> PH
    RT --> Loop
    Loop --> Tools
    RT --> Mem
    RT --> Swarm
    RT --> Mirage
    RT --> Ext
    RT --> Hot
    RT --> Recap
    EB --> Res
    Loop --> OAI
    Loop --> ANT
    Loop --> GGL
```

### Key Architectural Invariants
1. **Decoupled identity, runtime, and memory**: `Agent` (immutable definition), `Runtime` (execution kernel), and `MemoryManager` (persistent identity) can be swapped or scaled independently.
2. **Reversible disposers everywhere**: Hooks, tools, routes, MCP mounts, and hot plugins all return a `() -> None` disposer so live reloads never leak state.
3. **Bounded memory by default**: `EventBus` ring (`512`), `LogicalAgentRegistry` FIFO retention (`200`), `UserAdaptationEngine` bounded sets (`24` prefs / `12` corrections / `32` topics), and disk spill (`spill://`) above `16 KB`.
4. **Zero-bloat cold import**: Top-level `harness/__init__.py` uses lazy `__getattr__` imports so `import harness` completes in `~8.5 ms` and `545 KB` peak Python heap.

---

## Quickstart

### Install
```powershell
pip install -e .
```

### 1. Python SDK
```python
import asyncio
from harness import Agent, DEFAULT_SYSTEM_PROMPT, Runtime

async def main():
    rt = Runtime(
        storage="./.micro_harness_data",
        enable_coding_tools=True,
        enable_todo=True,
        enable_web_tools=True,
        enable_goal_tools=True,
        enable_delegation=True,
        enable_extensions=True,
        enable_hot_reload=True,
        enable_adaptation=True,
    )
    agent = Agent(
        id="assistant",
        model="nvidia:qwen/qwen4-35b-a3b",
        instructions=DEFAULT_SYSTEM_PROMPT,
    )
    res = await rt.run(agent, "Inspect the repo and summarize its structure.")
    print(res.output)
    rt.close()

asyncio.run(main())
```

### 2. SSE/REST Server + TypeScript TUI
Terminal 1 (server):
```powershell
$env:PYTHONPATH="src"
python -m harness.server --model nvidia:qwen/qwen4-35b-a3b --port 8765 --coding-tools
```
Terminal 2 (TypeScript TUI, zero `node_modules`):
```powershell
cd tui
node --experimental-strip-types src/index.ts --url http://127.0.0.1:8765
```

### 3. Docker
```powershell
docker compose up --build -d
curl http://127.0.0.1:8765/health
```
Or standalone:
```powershell
docker build -t microharness:latest .
docker run --rm -p 8765:8765 --env-file .env -v microharness_data:/data microharness:latest
```
The image runs as a non-root `harness` user on `python:3.12-slim` with a built-in `/health` check and a `256 MB` memory limit in `docker-compose.yml`.

---

## How It Was Optimized

Every optimization was guided by `benchmarks/resource_bench.py` and `tracemalloc` snapshots, with zero external profiling dependencies (`src/harness/core/resources.py` uses Windows `psapi.GetProcessMemoryInfo` / `kernel32.GetProcessTimes` and POSIX `/proc` / `resource`).

### Optimization Passes

1. **Lazy imports & `__slots__` dataclasses**:
   - Deferred all heavy modules inside `harness/__init__.py` via `__getattr__`.
   - Used `@dataclass(slots=True)` for `Message`, `ToolCall`, `ToolResult`, `StreamEvent`, `Usage`, `LogicalAgentState`, and `ResourceRecord`.
   - Result: `2,000` logical swarm agents occupy just `789.4 KB` (`0.39 KB`/agent).
2. **SQLite WAL batching & memory PRAGMAs (Run 17)**:
   - Enabled `PRAGMA journal_mode = WAL; PRAGMA synchronous = NORMAL; PRAGMA temp_store = MEMORY; PRAGMA cache_size = -16384;`.
   - Added reentrant `with mm.batch():` transaction coalescing (`_maybe_commit()`).
   - Result: `1,000` L1 appends dropped from `257.79 ms` -> `171.36 ms` unbatched, and **`21.49 ms` batched** (~`8x` faster).
3. **Catalog cache deduplication & tool schema caching (Run 17)**:
   - Popped parsed provider dicts out of `_RAW_CACHE` once loaded into `_PROFILE_CACHE` (eliminating duplicate dicts in RAM).
   - Cached serialized OpenAI tool schemas in `ToolRegistry._schemas_cache` (invalidated only on register/dispose).
   - Result: `catalog.load_10k_lookups` improved `82.37 ms` -> **`22.09 ms` (`3.7x` faster)**.
4. **Eliminating empty JSON/dict churn in hot message paths (Run 19)**:
   - `tracemalloc` profiling of `runtime.mock_100_turns` revealed `Message.from_dict()` and `json.loads("[]")` allocated ~75% of transient memory across 2,928 message instantiations.
   - Skipped `json.dumps`/`json.loads` when `tool_calls` is empty (`"[]"`), built `Message(...)` directly in `recent_session_messages()`, and avoided copying empty `images`/`metadata` dicts.
   - Lowered default `EventBus.max_event_history` from `2048` to `512` (4x smaller steady-state replay ring).
   - Result: `runtime.mock_100_turns` trimmed peak Python heap to **`1,579.5 KB`** (`40.3 MB` total RSS incl. CPython) and `agent.run` to **`+48.0 KB` RSS Δ**.

### Benchmark Progression (Run 16 -> Run 17 -> Run 19)

| Benchmark | Run 16 Baseline (ms) | Run 17 Opt (ms) | Run 19 Peak Py (KB) | Notes |
|---|---:|---:|---:|---|
| `cold_import` | 22.05 | 8.50 | 545.1 | `+0.0%` after hot-reload, extensions & adaptation |
| `catalog.load_10k_lookups` | 82.37 | 22.09 | 1,270.4 | 225 providers / 1,708 models |
| `memory.l1_1000_appends` | 257.79 | 171.36 | 39.3 | Individual commits |
| `memory.l1_1000_batched` | n/a | 21.49 | 33.5 | **8x faster** via `with mm.batch():` |
| `memory.l2_500_inserts` | 206.99 | 94.98 | 32.0 | SQLite FTS5 |
| `memory.l2_100_fts_queries` | 40.76 | 28.78 | 26.6 | Top-K BM25 |
| `memory.l3_100_bfs_queries` | 73.79 | 42.50 | 31.9 | Bounded depth-2 BFS |
| `swarm.spawn_2000_agents` | 38.53 | 22.52 | 789.4 | `~0.39 KB`/logical agent |
| `runtime.mock_100_turns` | 536.87 | 282.06 | 1,579.5 | `~40.3 MB` total process RSS |

Reproduce or check regressions anytime:
```powershell
python benchmarks/resource_bench.py --save benchmarks/baseline.json --markdown
python benchmarks/resource_bench.py --compare benchmarks/baseline.json
```

---

## Terminal-Bench & SWE-bench Results (`v0.1.0` & `v0.2.0-dev`)

![Terminal-Bench Task Score Comparison](benchmarks/benchmark_infographic_v0.1.0.jpg)

![microharness v0.1.0 vs v0.2.0-dev](benchmarks/benchmark_v010_vs_v020.jpg)

- **Official SWE-bench Verified (`libragent-swe-diverse-8`, `v0.2.0-dev`)**: **75.0% (`6/8` repositories solved, `0` exceptions)** across Django, Flask, Pylint, Pytest, scikit-learn, and Sphinx.
- **Official Terminal-Bench 2.1 (`tb21-code-debug`, `v0.1.0`)**: **66.7%** (`2/3` baseline) and **100%** Docker setup reliability (`14/14` containers, `0` setup errors, `~34-40 MiB` RAM).
- **`v0.2.0-dev` speed & token compression**: Turn-1 `repo_pulse`, batched `read_files`/`multi_edit`, `verify_cmd` fusion, 4-pass `seek_sequence`, `run_python_batch`, read deduplication, and `microCompact` cut tool calls by up to **62.5%** and input tokens by up to **64.4%** (`73/73` Python tests, `5/5` TUI tests, `39.69 MiB` peak RSS). See [BENCHMARK_REPORT_v0.1.0.md](BENCHMARK_REPORT_v0.1.0.md) for the full tables.

---

## Minimum and Peak System Requirements

Because LLM inference runs via remote APIs, `microharness` is I/O-bound and runs comfortably on minimal hardware:

| Tier | CPU | RAM | Storage | Notes |
|---|---|---|---|---|
| **Absolute Minimum** (server + headless CLI) | 1 vCPU (x64 / ARM64) | **128 MB** free (~40 MB RSS used) | **50 MB** | Raspberry Pi Zero 2 W, \$5 VPS, or micro container |
| **Peak Harness Performance** (server + TS TUI + SQLite WAL + 10k logical swarm) | **2 vCPU** | **256 MB** free (512 MB total w/ Node.js TUI) | **200 MB** SSD | Keeps SQLite WAL cache (`16 MB`) fully resident with zero contention |
| **With Local Offline Mirage** (optional local vision) | **4 cores** | **2-4 GB** | **2 GB** | Only required if using local `cactus.Mirage()` instead of API vision |

Software: Python `3.11+` (core has zero pip deps). Node.js `22+` optional for the TypeScript TUI (`zero node_modules`).

---

## Documentation

- [REFERENCE.md](REFERENCE.md) - Complete living manual of CLI flags, env vars, all 16 REST/SSE endpoints, 18 event types, `Runtime`/`Agent` params, 20 built-in tools, hot-reload plugin API, adaptation, and TUI shortcuts.
- [cookbook.md](cookbook.md) - Step-by-step developer integration guide.
- [benchmark.md](benchmark.md) - Full historical log of Runs 1-19.
- [SOUL.md](SOUL.md) & [personality.yaml](personality.yaml) - Decoupled agent identity, voice, and per-role swarm overlays.

---

## Star History

[![Star History Chart](https://api.star-history.com/svg?repos=micro-harness/micro-harness&type=Date)](https://star-history.com/#micro-harness/micro-harness&Date)

---

## License

MIT License. Copyright (c) 2026 TrixSec. See [LICENSE](LICENSE).
