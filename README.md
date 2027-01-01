<p align="center">
  <img src="https://raw.githubusercontent.com/zeroharness-ai/zeroharness/main/assets/zeroharness-mark.png" alt="ZeroHarness Icon" width="72" />
  <br />
  <img src="https://raw.githubusercontent.com/zeroharness-ai/zeroharness/main/assets/zeroharness-logo.svg" alt="ZeroHarness" width="540" />
</p>

# ZeroHarness v0.4.19 - Developer Preview

![ZeroHarness Web UI Demo](https://raw.githubusercontent.com/zeroharness-ai/zeroharness/main/docs/assets/zeroharness-demo.gif)

> **Developer Preview (`v0.4.19`, Co-building with developers):** `zeroharness` ships a **zero-pip-dependency Python agent runtime (`dependencies = []`)** and a **pre-built local Web UI** bundled in the wheel (Node.js `22+` is only needed if you develop `web-app/`). Public Python APIs, REST/SSE/WebSocket event schemas, SQLite storage layout, and CLI flags may evolve before `v1.0.0`. The legacy TypeScript/Python TUI is discontinued and cut off at `v0.4.0`.

The lightest, zero-pip-dependency Python agent runtime & local Web UI for developers, built in the open by **TrixSec**, featuring grounded non-hallucinating `MEMORY.md`, cache-stable deferred `tool_search`, streaming read-only tool pre-execution, 4-pass fuzzy edits, on-demand `/connector` MCP builder, non-blocking questions & live steering, interactive Approval Dock, live WebSocket CDP browser, built-in workspace file explorer/editor, Mirage image perception, and SSE/REST streaming.

[![PyPI](https://img.shields.io/pypi/v/zeroharness.svg)](https://pypi.org/project/zeroharness/)
[![Python](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/)
[![Dependencies](https://img.shields.io/badge/runtime%20deps-0-brightgreen.svg)](#minimum-and-peak-system-requirements)
[![License: MIT](https://img.shields.io/badge/license-MIT-yellow.svg)](LICENSE)
[![Stars](https://img.shields.io/github/stars/zeroharness-ai/zeroharness?style=social)](https://github.com/zeroharness-ai/zeroharness)
[![Views](https://hits.sh/github.com/zeroharness-ai/zeroharness.svg?label=views&color=555555)](https://hits.sh/github.com/zeroharness-ai/zeroharness/)

<p align="left">
  <a href="https://pypi.org/project/zeroharness/"><img src="https://img.shields.io/pypi/dm/zeroharness?style=for-the-badge&logo=pypi&logoColor=white&color=orange" alt="PyPI Downloads"></a>
</p>

---

## Highlights

- **Zero required dependencies**: Pure Python stdlib core (`dependencies = []`). Node.js `22+` only needed when developing the Web UI (`web-app/`) or running the discontinued TUI (cut off at `v0.4.0`).
- **Bundled Local Web UI (v0.4.0)**: Single-command launcher (`zeroharness web`), lazy-loaded code-split bundles, unified provider configuration, full session management (pin, rename, fork, export, archive, delete), Intelligent UI rendering, and native OS workspace picker.
- **Real-time WebSocket Live Browser (`/browser/ws`)**: Zero-dependency full-duplex CDP screencast streaming raw JPEG frames to a GPU-decoded `ImageBitmap` canvas with `TCP_NODELAY`, hover/drag/scroll/clipboard shortcuts, and one-click **Send to chat** screenshot capture.
- **Workspace File Explorer, Viewer & Live Editor (`/files/*`)**: Collapsible workspace tree, recursive search, Markdown renderer (frontmatter pills, GFM tables, KaTeX, Mermaid diagrams, syntax-highlighted code fences), syntax-highlighted code viewer with in-file find, live split/source editor (`Ctrl+S` save), and automatic `file.changed` sync on agent edits.
- **Provider-agnostic multi-transport engine**: Lazy `O(1)` provider catalog with OpenAI-compatible keep-alive pooling, OpenAI Responses (`summary: "detailed"`), native Anthropic (3-breakpoint ephemeral prompt caching), and native Google transports, plus model-accurate reasoning effort tiers (`resolve_model_efforts` with live API metadata precedence).
- **Deferred tool discovery (`tool_search`)**: Core file, shell, search, and interaction tools load immediately while 18+ extended tools (`web_fetch`, `web_search`, `browser`, `lsp_*`, `task_*`, `team_*`, `send_message`, `monitor`, `config_manage`, `schedule_wakeup`, MCP resources, etc.) stay deferred until requested—keeping Turn 1 context lean.
- **Grounded, non-hallucinating `MEMORY.md` (v0.3.0)**: Dual-scope (`global` + `workspace`) typed Markdown notes (`user`, `feedback`, `project`, `reference`) with staleness tagging, bounded truncation, and zero speculative user-profile hallucination.
- **Zero-dependency headless browser (`browser`)**: Built-in Chrome/Edge CDP driver with `@e1` accessibility snapshot refs, `click`, `fill`, `screenshot`, and JS evaluation.
- **Non-blocking swarm delegation + live steering**: Parents spawn child agents asynchronously, keep working in parallel, steer running subagents via `send_message`, and receive `<subagent_completion>` / `<task-notification>` updates automatically.
- **Idle session recaps (`※ recap:`)**: Automatic or `/recap`-triggered concise session summaries (`Goal`, `Current task`, `Next action`) with configurable idle threshold.
- **Open-ended hot-reload**: Modify `SOUL.md`, `personality.yaml`, any `src/harness/**/*.py` module, or drop a plugin into `<storage>/hot_plugins/*.py` (`register_tool`, `register_route`, `plugins.hook`, `event_bus`) with zero server restart.
- **Universal plugin & MCP installer**: Install from any GitHub URL or `skills.sh` across standard manifest (`.claude-plugin/plugin.json`), Codex (`.codex-plugin/plugin.json`), Antigravity (`plugin.json`), or generic `SKILL.md` / `.mcp.json` layouts.
- **Mirage image perception pipeline**: Content-addressed SHA-256 `image_id` SQLite cache with automatic vision routing.
- **Legacy TypeScript TUI *(Discontinued after v0.4.0)***: Chronological `Thought #N` + `●`/`⎿` tool tree, colored diffs, `/undo`/`/revert`, and interactive prompts. Last updated in `v0.4.0`; replaced by the bundled Web UI (`zeroharness web`).

---

## Architecture

```mermaid
flowchart TB
    subgraph Clients["Clients & Interfaces"]
        Py["Python SDK"]
        Web["Bundled React Web UI"]
        TUI["TypeScript TUI (Zero Deps)"]
        SSE["REST / SSE / WS Clients"]
    end

    subgraph Server["SSEServer (REST + SSE + WebSocket)"]
        API["Modular Routes: files, browser, providers, sessions"]
        Guard["Localhost Origin/Host Guard + Optional Bearer Auth"]
        CustomRoutes["Hot-Plugged Custom Routes"]
    end

    subgraph Kernel["ZeroHarness Execution Kernel"]
        RT["Runtime & Lifecycle"]
        EB["EventBus (seq, replay, durable sink)"]
        PH["PluginHost (agent/pre-step, tools/execute)"]
        Loop["ReAct Execution Loop (Streaming Pre-Exec)"]
        Tools["ToolRegistry (Modular Per-Tool Packages + ToolSearch)"]
    end

    subgraph Subsystems["Modular Subsystems"]
        Mem["Grounded MEMORY.md + Session Memory + Auto-Dream"]
        Swarm["Swarm & SubagentDelegator (Fork, Presets, Teams)"]
        Mirage["Mirage Image Pipeline (SHA-256 Cache)"]
        Ext["ExtensionManager (Plugins, Skills & MCPs)"]
        Hot["HotReloader (Live Modules, Tools, Routes)"]
        Recap["Idle Session Recap + Hooks + FileHistory"]
        Res["ResourceRecorder (CPU, RSS, Peak Py, TTFT)"]
    end

    subgraph Providers["Provider-Agnostic Transport Layer"]
        OAI["OpenAI-Compat (Keep-Alive Pool)"]
        ANT["Anthropic Native (3-Breakpoint Cache)"]
        GGL["Google Native"]
    end

    Py --> RT
    TUI <--> API
    SSE <--> API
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

### Repository & Modular Tool Layout

Every built-in tool family is isolated in its own directory under `src/harness/tools/` (with backwards-compatible top-level facades so existing imports and KV-cache tool registration order remain unchanged). See [src/harness/tools/README.md](src/harness/tools/README.md) for the full map.

```text
zeroharness/
├── docs/                  # Cookbook, benchmark history & reports, release notes
│   ├── cookbook.md
│   ├── benchmark.md
│   ├── BENCHMARK_REPORT_v0.1.0.md
│   └── releases/          # v0.1.0.md, v0.3.0.md
├── src/harness/
│   ├── core/              # Lean execution kernel: runtime, agent, types, events, config, settings, credentials, timeout_policy
│   ├── context/           # prompts, context, context_inspect, compaction, instructions, repo_pulse, time_context, soul, prompt_suggestion
│   ├── services/          # session_memory, auto_dream, recap, session_title, file_history, checkpoints, automations, jobs, goals
│   ├── security/          # permissions, approval, guards, plan_mode
│   ├── extensibility/     # plugins, hooks, skills, extensions, commands, hot_reload
│   ├── telemetry/         # resources (CPU/RSS/Peak Py/TTFT), telemetry
│   ├── architectures/     # ReAct loop (streaming read-only tool pre-execution, permission gates, recovery)
│   ├── providers/         # Lazy provider catalog, OpenAI-compat keep-alive pool, Anthropic/Google transports, cost estimator
│   ├── memory/            # SQLite WAL session store, FTS5 episodic memory, consolidation
│   ├── perception/        # Mirage image perception pipeline (SHA-256 cache)
│   ├── swarm/             # SubagentDelegator, built-in presets (Explore/Plan/Verification), fork & worktree isolation, task board
│   ├── streaming/         # Zero-dependency HTTP/SSE server & live event stream protocol
│   └── tools/             # 29 modular per-tool packages + ToolRegistry & SpillStore
│       ├── base.py        # ToolSpec, @tool decorator, JSON-schema derivation
│       ├── registry.py    # Cache-stable append-only ToolRegistry + deferred schema loading
│       ├── shared/        # FileReadTracker, fuzzy-edit/syntax helpers, shared task/team state
│       ├── AgentTool/     # Subagent delegation & presets
│       ├── AskUserQuestionTool/ # Interactive 1-4 question prompts (ask_user)
│       ├── BashTool/      # Guarded shell execution & exit-code semantics
│       ├── BriefTool/     # User-facing progress briefs (brief_user)
│       ├── BrowserTool/   # Zero-dependency headless Chrome/Edge CDP driver
│       ├── CodeModeTool/  # Sandboxed Python batch execution
│       ├── ConfigTool/    # Runtime setting validation & get/set (config_manage)
│       ├── CronTool/      # Recurring & one-shot schedules (cron_*, automation)
│       ├── FileReadTool/  # read_file, read_files, code_outline
│       ├── FileEditTool/  # edit_file (4-pass fuzzy), multi_edit, apply_patch
│       ├── FileWriteTool/ # write_file with syntax check & verify_cmd
│       ├── GlobTool/      # Newest-first mtime glob matching
│       ├── GrepTool/      # Regex search (content, files_with_matches, count, multiline)
│       ├── LSPTool/       # Language Server Protocol diagnostics & navigation
│       ├── MCPTool/       # MCP server mounts & resource readers
│       ├── MemoryTool/    # Grounded dual-scope MEMORY.md manager
│       ├── MonitorTool/   # Non-blocking condition watch loops
│       ├── NotebookEditTool/ # Jupyter .ipynb cell replace/insert/delete
│       ├── PlanModeTool/  # enter_plan_mode / exit_plan_mode
│       ├── SendMessageTool/ # Teammate messaging, * broadcast, live subagent steering
│       ├── SleepTool/     # Non-blocking schedule_wakeup & sleep_wait
│       ├── TaskTools/     # task_create, task_get, task_list, task_update, task_output, task_stop
│       ├── TeamTools/     # team_create, team_delete (disk-persisted teams)
│       ├── TodoTool/      # Session todo store
│       ├── ToolSearchTool/ # Deferred tool discovery (select:, +required, keyword ranking)
│       ├── WebTools/      # web_fetch & web_search
│       └── WorktreeTool/  # create_worktree & exit_worktree
├── tui/src/               # Zero-node_modules TypeScript TUI (Node.js 22+)
│   ├── index.ts           # CLI entrypoint
│   ├── app.ts             # Interactive TUI orchestrator
│   ├── network/           # REST + SSE client (client.ts)
│   ├── input/             # Keyboard shortcuts & SGR mouse parser (parser.ts)
│   ├── render/            # Markdown, tables, palettes, theme, stream renderer
│   └── tests/             # Node native test runner suite
└── tests/                 # Domain-grouped pytest suite (core/, tools/, memory/, extensibility/, swarm/, providers/, phases/)
```

### Key Architectural Invariants
1. **Decoupled identity, runtime, and memory**: `Agent` (immutable definition), `Runtime` (execution kernel), and `MemoryManager` (persistent identity) can be swapped or scaled independently.
2. **Reversible disposers everywhere**: Hooks, tools, routes, MCP mounts, and hot plugins all return a `() -> None` disposer so live reloads never leak state.
3. **Bounded memory & cache-stable tools**: `EventBus` ring (`512`), `LogicalAgentRegistry` FIFO retention (`200`), grounded `MEMORY.md` truncation (`200` lines / `25 KB`), disk spill (`spill://`) above `16 KB`, and append-only `ToolRegistry` ordering so prompt KV caches never invalidate mid-session.
4. **Zero-bloat cold import**: Top-level `harness/__init__.py` uses lazy `__getattr__` imports so `import harness` completes in `~8.5 ms` and `545 KB` peak Python heap.

---

## Quickstart

### Install
```powershell
pip install zeroharness
# or from source:
pip install -e .
```

### 1. Python SDK
```python
import asyncio
from harness import Agent, DEFAULT_SYSTEM_PROMPT, Runtime

async def main():
    rt = Runtime(
        storage="./.zeroharness_data",
        enable_coding_tools=True,
        enable_todo=True,
        enable_web_tools=True,
        enable_goal_tools=True,
        enable_delegation=True,
        enable_extensions=True,
        enable_hot_reload=True,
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

### 2. One-Command Web UI (Auto-Opens Browser)
Starts the Python backend + serves the bundled React Web UI on a single port (`http://127.0.0.1:8765`, auto-picking the next free port if busy) and opens it directly in your browser — **no Node.js required for end users**:
```powershell
zeroharness web
# or: zeroharness-web
# or: python -m harness.web
# headless/SSH (don't open browser): zeroharness web --no-open
# contributor HMR mode (backend + Vite together): zeroharness web --dev
```

### 3. SSE/REST Server + TypeScript TUI *(Discontinued - Cut off at v0.4.0)*
> **Discontinued Notice:** The TypeScript TUI (and `--tui` CLI) is **discontinued** and cut off at **`v0.4.0`** (the last version where it was updated). Use the one-command Web UI (`zeroharness web`) instead.

Terminal 1 (server):
```powershell
zeroharness-server --model nvidia:qwen/qwen4-35b-a3b --port 8765 --coding-tools
```
Terminal 2 (TypeScript TUI, zero `node_modules`):
```powershell
cd tui
node --experimental-strip-types src/index.ts --url http://127.0.0.1:8765
```

### 4. Docker
```powershell
docker compose up --build -d
curl http://127.0.0.1:8765/health
```
Or standalone:
```powershell
docker build -t zeroharness:latest .
docker run --rm -p 8765:8765 --env-file .env -v zeroharness_data:/data zeroharness:latest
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

- **Head-to-Head vs Claude Code (`v0.4.18`, `waymap` & `agentic_harness`):**
  - **Step 1 prompt + tool schema overhead:** `9,995` tokens vs `29,490` (**3.0x leaner**).
  - **Turn 1 repo audit (`waymap`):** `10` steps / `9` tool calls / **`313,576` input tokens** vs Claude Code's `10` steps / `9` tool calls / `519,985` input tokens (**40% less**).
  - **Turn 2 multi-file edit + `py_compile`:** `6` steps / `5` tools / **`353,372` input tokens (completed)** vs Claude Code's `95` steps / `92` tools / `10,565,130` input tokens (hit output limit & failed) (**30x fewer tokens**).
  - **Live 3-subagent core footprint:** **`58.9 MB` WS** (`1` Python process, `9` threads) vs `345.2 MB` WS (`2` processes, `31` threads) for 1 Claude Code session (**5.9x lighter core**).
  - **Current test suite:** **`156/156` Python tests passing**.
- **Official SWE-bench Verified (`libragent-swe-diverse-8`, `v0.2.0-dev`)**: **75.0% (`6/8` repositories solved, `0` exceptions)** across Django, Flask, Pylint, Pytest, scikit-learn, and Sphinx.
- **Official Terminal-Bench 2.1 (`tb21-code-debug`, `v0.1.0`)**: **66.7%** (`2/3` baseline) and **100%** Docker setup reliability (`14/14` containers, `0` setup errors, `~34-40 MiB` RAM).
- **`v0.2.0-dev` speed & token compression**: Turn-1 `repo_pulse`, batched `read_files`/`multi_edit`, `verify_cmd` fusion, 4-pass `seek_sequence`, `run_python_batch`, read deduplication, and `microCompact` cut tool calls by up to **62.5%** and input tokens by up to **64.4%** (`73/73` Python tests, `5/5` TUI tests, `39.69 MiB` peak RSS). See [docs/BENCHMARK_REPORT_v0.1.0.md](docs/BENCHMARK_REPORT_v0.1.0.md) for the full tables.

---

## Minimum and Peak System Requirements

Because LLM inference runs via remote APIs, ZeroHarness is I/O-bound and runs comfortably on minimal hardware:

| Tier | CPU | RAM | Storage | Notes |
|---|---|---|---|---|
| **Absolute Minimum** (server + headless CLI) | 1 vCPU (x64 / ARM64) | **128 MB** free (~40 MB RSS used) | **50 MB** | Raspberry Pi Zero 2 W, \$5 VPS, or micro container |
| **Peak Harness Performance** (server + TS TUI + SQLite WAL + 10k logical swarm) | **2 vCPU** | **256 MB** free (512 MB total w/ Node.js TUI) | **200 MB** SSD | Keeps SQLite WAL cache (`16 MB`) fully resident with zero contention |
| **With Local Offline Mirage** (optional local vision) | **4 cores** | **2-4 GB** | **2 GB** | Only required if using local `cactus.Mirage()` instead of API vision |

Software: Python `3.11+` (core has zero pip deps). Node.js `22+` only needed for developing `web-app/` (legacy TypeScript TUI is discontinued and cut off at `v0.4.0`).

---

## Documentation

- [REFERENCE.md](REFERENCE.md) - Complete living manual of CLI flags, env vars, REST/SSE endpoints, event types, `Runtime`/`Agent` params, built-in tools, hot-reload plugin API, and TUI shortcuts.
- [docs/README.md](docs/README.md) - Documentation index (cookbook, benchmarks, release notes).
- [docs/cookbook.md](docs/cookbook.md) - Step-by-step developer integration guide.
- [docs/benchmark.md](docs/benchmark.md) - Full historical log of Runs 1-21 (including `v0.4.18` vs Claude Code head-to-head).
- [src/harness/tools/README.md](src/harness/tools/README.md) - Per-tool directory map.
- [personality.yaml](personality.yaml) - Decoupled agent identity, voice, and per-role swarm overlays.

---

## Contributing

Contributions are welcome! Feel free to open an issue or pull request on [GitHub](https://github.com/zeroharness-ai/zeroharness).

---

## Star History

[![Star History Chart](https://api.star-history.com/svg?repos=zeroharness-ai/zeroharness&type=Date)](https://star-history.com/#zeroharness-ai/zeroharness&Date)

---

## License

MIT License. Copyright (c) 2026 TrixSec. See [LICENSE](LICENSE).
