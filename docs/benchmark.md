# `zeroharness` v0.1.0 Benchmarks

Running log of performance, space/time complexity, and live end-to-end verification benchmarks across development phases.

Reproduce with:
```powershell
python zeroharness/benchmarks/run_benchmarks.py
```

---

## Run 1 - Phase 1 + Phase 2 Baseline (2026-12-21)

- **Environment**: Windows, Python `3.14.0`, zero required runtime dependencies (`dependencies = []`)
- **Live model**: `nvidia:qwen/qwen4-35b-a3b` (`https://integrate.api.nvidia.com/v1`, `stream_options.include_usage=true`)
- **Secrets**: loaded from `harness/.env` (gitignored, never printed)

### 1. Startup & Footprint

| Metric | Measured | Target | Complexity |
|---|---|---|---|
| Cold import (fresh subprocess, median of 3) | `32.37 ms` (min `21.48 ms`, max `61.73 ms`) | `< 25-35 ms` | `O(1)` lazy exports |
| Traced memory on `import harness` | `461.3 KB` (peak `542.9 KB`) | `< 2 MB` | `O(1)` |
| Required external runtime deps | `0` | `0` | - |

### 2. Provider Catalog

| Metric | Measured | Complexity |
|---|---|---|
| Built-in providers | `225` | `O(P)` lazy dict |
| Built-in models | `1,708` | `O(M)` per loaded profile |
| Catalog file size on disk (`catalog.json`) | `136.6 KB` | - |
| Lazy first load | `2.43 ms` | one-time |
| 10,000 provider lookups | `1.15 ms` (`0.115 µs` avg) | `O(1)` |

### 3. Memory Engine (SQLite WAL + FTS5 + Graph) & Spill

| Metric | Measured | Complexity |
|---|---|---|
| L1 session append (`1,000` turns) | `95.0 ms` (`0.095 ms`/append) | `O(1)` amortized WAL |
| L2 episodic insert (`500` episodes) | `176.1 ms` | `O(log N)` FTS5 update |
| L2 FTS5 search (`500` episodes, top-6) | `1.805 ms`/query | `O(log N + K)` |
| L3 graph BFS (`200` nodes / `199` edges, depth 2, cap 12) | `0.586 ms`/query (`7` facts) | `O(B^d)` bounded |
| Spill-to-disk (`100 KB` output → preview) | `4.26 ms` (`1,167 B` in L0 RAM) | `O(1)` L0 preview |

### 4. Live End-to-End Tests (`nvidia:qwen/qwen4-35b-a3b`)

| Test | Session ID | Status | Latency | Usage (`in / out / total`) | Key Assertions |
|---|---|---|---|---|---|
| **A. Streaming + live token usage** | `sess_1dae6890f7b2` | `PASS` | `1,924.1 ms` | `42 / 61 / 103` | `10` thinking chunks, `25` token chunks, live usage parsed |
| **B. Tool call + waterfall hook + spill** | `sess_193ac59bc4bf` | `PASS` | `3,661.7 ms` | `855 / 212 / 1,067` | `2` steps, `tools/execute` hook fired, `spill://` triggered, model extracted both head (`8.99ms`) and tail (`HEALTHY`) |
| **C. Memory export/import + recall + isolation** | `s_recalled` | `PASS` | `2,004.0 ms` | `140 / 69 / 209` | Brand-new `Runtime` recalled `ORION-42` & `OrionDB (SQLite-FTS5)`; `intruder` namespace blocked (`0` episodes) |
| **D. Live TCP `SSEServer` (`/runs/stream`)** | `sess_ec8fb78ebfb5` | `PASS` | `2,029.0 ms` | `41 / 101 / 142` | `60` SSE frames, monotonic IDs, `59` replayed via `replay_since` |

### 5. Identified Optimization Opportunity

- **True incremental TTFT in `OpenAICompatTransport`**: In Test A, `ttft_ms == total_ms` (`1,924.1 ms`) because `_iter_sse_lines` reads all SSE lines before returning from the worker thread. Bridging lines incrementally via `loop.call_soon_threadsafe` into an `asyncio.Queue` (keeping stdlib zero-dep!) will stream tokens to UIs/TUIs immediately as NVIDIA emits each chunk.

---

## Run 2 - Phase 3: Consolidation, Compaction & Proactive Triggers (2026-12-21)

Pluggable architectures were removed from Phase 3 scope per decision; `ReActArchitecture` remains the single lightweight default loop.

### 1. Automated Suite

- `python -m pytest micro-harness/tests -v`: **`11 passed in 0.52s`**
  - Added `test_rule_based_consolidation`, `test_llm_assisted_consolidation`, `test_context_compactor_preserves_head_and_recent`, `test_proactive_event_triggers_and_disposer`.

### 2. Live End-to-End Test (`nvidia:qwen/qwen4-35b-a3b`)

| Check | Status | Latency | Usage (`in / out / total`) | Notes |
|---|---|---|---|---|
| **Proactive `deploy` trigger** | `PASS` | `10,775.1 ms` | `46 / 1,104 / 1,150` | `runtime.on_event("deploy", ...)` + `runtime.emit_trigger(...)` dispatched cleanly |
| **Memory consolidation** | `PASS` (graceful fallback) | `6,357.2 ms` | - | Reasoning model hit `max_tokens=512` during thinking; fell back cleanly to `mode=rule` (`ep=1`, session summary persisted) |

### 3. Next Optimization Note

- Give LLM-assisted `MemoryConsolidator` a higher default `max_tokens` (e.g., `1536`) or disable reasoning for JSON extraction so reasoning models emit full JSON without falling back to rule mode.

---

## Run 3 - Phase 4: Lightweight Swarm Engine & Multi-Turn Context (2026-12-21)

Built-in CAS revisions, dependency-gated claiming, advisory write-scope overlap warnings, MAX_ANCESTOR_HOPS = 8, bounded FIFO recent retention, and spawn pause gates.py` (`MAX_ANCESTOR_HOPS = 8`, bounded FIFO recent retention `recent_cap = 200`, spawn pause gate).

### 1. Automated Suite

- `python -m pytest micro-harness/tests -v`: **`14 passed in 0.71s`**
  - Added `test_registry_2000_agents_bounds_and_pause`, `test_task_board_cas_deps_and_overlap`, `test_swarm_dag_concurrency_cap_and_mailbox`.

### 2. Swarm Scale & Footprint Benchmark

| Metric | Measured | Target | Complexity |
|---|---|---|---|
| Spawn `2,000` logical agents | `34.39 ms` | `< 100 ms` | `O(1)` per spawn |
| RAM delta for `2,000` logical agents | `778.9 KB` (`0.39 KB`/agent) | `1-2 KB`/agent | `O(N)` (`10k ≈ 3.9 MB`) |

### 3. Live End-to-End Tests (`nvidia:qwen/qwen4-35b-a3b`)

| Check | Status | Details |
|---|---|---|
| **Swarm DAG (`mem_note` ∥ `sse_note` → `synth`)** | `PASS` | `peak_conc=2`, `spawned=3`, `9,413.2 ms` - synthesized both upstream points accurately |
| **Same-session multi-turn (`sess_multiturn_test`)** | `PASS` | 3 turns: `FALCON-9`, `Zig`, `DuckDB` all recalled (`57 → 147 → 263` input tokens; `l1_msgs: 2 → 4 → 6`) |
| **Same-session multi-turn (`sess_p4_multiturn`)** | `PASS` | 3 turns: `NOVA-7`, `9090`, `SSE` all recalled (`"NOVA-7, port 9090, SSE protocol."`) |

---

## Run 4 - Phase 5: Incremental TTFT, Native Transports, MCP Adapter & CLI (2026-12-21)

Lazy zero-SDK `x-api-key` vs. Bearer auth split and reversible disposer-based MCP tool mounting.

### 1. Automated Suite

- `python -m pytest micro-harness/tests -v`: **`16 passed in 0.71s`**
  - Added `test_transport_routing_and_anthropic_auth`, `test_mcp_tool_adapter_mount_and_unmount`.

### 2. Live End-to-End Tests (`nvidia:qwen/qwen4-35b-a3b`)

| Check | Status | Measured | Details |
|---|---|---|---|
| **Incremental SSE TTFT** | `PASS` | **`582.3 ms` TTFT** / `1,386.0 ms` total | `incremental=True` (**3.3x faster TTFT** vs Run 1's `1,924.1 ms`); `46` chunks, `39 / 82 / 121` tokens |
| **Same-session multi-turn (`sess_p5_multiturn`)** | `PASS` | 3 turns | `{'tag': True, 'python': True, 'fts5': True}` (`v0.5-alpha`, `3.11`, `SQLite FTS5`) |
| **LLM-assisted consolidation (`max_tokens=1536`)** | `PASS` | `mode=llm` | Extracted **`ep=1`, `ent=6`, `rel=5`** with zero fallback |

---

## Run 5 - Permission / Access Modes (`Read Only`, `Workspace Write`, `Full access`) (2026-12-21)

Patterns.mode` event, compact model-visible policy line).

### 1. Automated Suite

- `python -m pytest micro-harness/tests -v`: **`18 passed in 0.68s`**
  - Added `test_parse_and_policy_matrix`, `test_runtime_session_mode_switch_and_enforcement`.

### 2. Live Same-Session Multi-Turn Mode Switch (`nvidia:qwen/qwen4-35b-a3b`)

| Turn | Mode | Result |
|---|---|---|
| 1 | `Read Only` | Reported **Read Only** accurately; stored `ATLAS-3` |
| 2 | `Workspace Write` | Blocked write outside workspace with `PERMISSION_DENIED` (`outside_exists=False`) |
| 3 | `Full access` | Recalled `ATLAS-3` and reported **Full access** accurately |

All checks passed: `{'t1_ro': True, 't2_blocked': True, 't3_context': True, 't3_fa': True}`.

---

## Run 6 - `time-context` & `context.injection` Events (2026-12-21).ts`, `README.md`): exact 3-line timestamp/zone/elapsed snapshot, `refresh_interval_ms` scheduling (default `600_000`), `<system-reminder>` framing, and durable `context.injection` event with `form: "snapshot"` and `supersedes_earlier: true`.

### 1. Automated Suite

- `python -m pytest micro-harness/tests -v`: **`20 passed in 0.96s`**
  - Added `test_format_duration_and_refresh_interval`, `test_runtime_emits_context_injection_event`.

### 2. Live Same-Session Multi-Turn (`nvidia:qwen/qwen4-35b-a3b`)

- Turn 1 emitted `context.injection` (`durable=True`, `source=time-context`, `supersedes=True`, `elapsed=unavailable`); model reported `2026-12-21`, `India Standard Time (+05:30)`, `03:06`.
- Turn 2 emitted `context.injection` (`elapsed=1s`); model recalled **`Vicky`** and **`1 second elapsed`**.

---

## Run 7 - Standard Mode Session Plugins (`agent-instructions`, `tool-todo`) (2026-12-21)

Workspace instruction hierarchy with automatic deduplication.md`.

### 1. Automated Suite

- `python -m pytest micro-harness/tests -v`: **`23 passed in 0.97s`**
  - Added `test_agent_instructions_dedup_order_and_budget`, `test_runtime_standard_plugins_emit_events`, `test_todo_parallel_in_progress_guard`.

### 2. Live Same-Session Multi-Turn (`nvidia:qwen/qwen4-35b-a3b`)

All Standard-mode plugins active together (`DEFAULT_SYSTEM_PROMPT` + `agent_instructions=True` + `time_context=True` + `enable_todo=True`):
- Turn 1 emitted `context.injection` (`source=agent-instructions`, `files=['AGENTS.md']`), `context.injection` (`source=time-context`), and `todo.updated` (`count=2`); model replied: *"Checklist created; our project codename is HYPERION."*
- Turn 2 called `todo_read` and recalled: *"\"Ship v0.2\" is in progress, \"Audit memory\" is completed, and the project codename is HYPERION."*

---

## Run 8 - Phase 6: Built-in Coding Tools & Repeat-Tool Guard (2026-12-21).patch.yml` (PowerShell on Windows / `sh` on POSIX).

### 1. Automated Suite

- `python -m pytest micro-harness/tests -v`: **`25 passed in 1.47s`**
  - Added `test_fs_and_shell_tools_with_permissions`, `test_repeat_tool_guard_emits_context_injection`.

### 2. Live Coding Multi-Turn (`nvidia:qwen/qwen4-35b-a3b`)

- Turn 1 created `calc.py` with `print(6 * 7)` and ran it → `42` (`exit=0`, `4` steps).
- Turn 2 **caught a real bug**: `edit_file`'s substring argument `target` was listed in `_PATH_ARG_KEYS`, causing `PermissionPolicy` to reject `"6 * 7"` as an out-of-workspace path. Fixed immediately in `core/permissions.py` by removing `"target"` from `_PATH_ARG_KEYS`.
- All checks passed: `{'exists': True, 't1_42': True, 't2_100': True}`.

---

## Run 9 - Phases 7 & 8: Resume/Fork, Skills, Jobs, Full SSE/REST API & TUI (2026-12-21)

### 1. Automated Suite

- `python -m pytest micro-harness/tests -v`: **`29 passed in 1.84s`**
  - Phase 7: `test_session_list_fork_and_permission_replay`, `test_lazy_skill_registry_emits_context_injection`, `test_background_job_lifecycle`.
  - Phase 8: `test_sse_server_rest_endpoints` (`/presets`, `/providers`, `/sessions`, `/sessions/{id}/permission`, `/sessions/{id}/history`).

### 2. Final Lightweightness Check

- Cold import (`import harness`): **`5.32 ms`**
- Required runtime dependencies: **`0`** (`dependencies = []`)
- Built-in provider catalog: **`225` providers / `1,708` models (`136.6 KB`)**
- Swarm logical agent footprint: **`0.39 KB`/agent** (`2,000` agents in `34.39 ms` / `778.9 KB`)
- Live incremental TTFT (`nvidia:qwen/qwen4-35b-a3b`): **`582.3 ms`**

---

## Run 10 - Built-in `mirage` Image Handling Pipeline (2026-12-21)

Patterns.mjs`, `providers.mjs`, `server.mjs`): pure-stdlib magic-byte detection (`png`/`jpeg`/`gif`/`webp`), SHA-256 content-addressed `image_id` cached in SQLite WAL (`mirage.db`), untrusted visual-text prompt-injection scan, and exact routing (`mirage_enabled=True` → Mirage; disabled + vision model → direct; disabled + non-vision model → auto-fallback to Mirage).

### 1. Automated Suite

- `python -m pytest micro-harness/tests -v`: **`31 passed in 1.89s`**
  - Added `test_detect_image_and_injection_scan`, `test_mirage_routing_cache_and_persistence`.

### 2. Live Auto-Fallback & Cache Hit Multi-Turn (`nvidia:qwen/qwen4-35b-a3b`)

- Turn 1 (`mirage_enabled=False`, auto-fallback): `context.injection source=mirage image_id=img_90490018b5ce cache_hit=False` → `` `TOKEN_EXPIRED_401` ``.
- Turn 2 (same image resent): `context.injection source=mirage image_id=img_90490018b5ce cache_hit=True` → **Retry** button, `cached="true"`.
- **Total Mirage processor calls**: **`1`** (same image never reprocessed).

---

## Run 11 - Real Screenshot Test with Local `cactus.Mirage()` (2026-12-21)

Tested on the actual uploaded permission-mode screenshot (`media_1797802269211_624ae42d.png`, `231x141`, `10,893 bytes`) through local `cactus.Mirage()` → `MiragePipeline` SQLite cache → `nvidia:qwen/qwen4-35b-a3b`.

- **Local `cactus.Mirage()` latency**: `3,464.9 ms` (Turn 1 only)
- **Turn 1**: `context.injection source=mirage image_id=img_5d03c7edc725 cache_hit=False` → OCR: `Read Only | E | Workspace Write | V | 0 | Full access` → Qwen 4 correctly identified all 3 permission-mode options.
- **Turn 2 (same image resent)**: `context.injection source=mirage image_id=img_5d03c7edc725 cache_hit=True` → Qwen 4 confirmed `cached="true"` and listed all 3 options.
- **Total `cactus.Mirage()` calls**: **`1`** (0 redundant inference on Turn 2).
- **Note**: NVIDIA NIM hosted image endpoints returned `HTTP 503 content safety screening is temporarily unavailable` during the probe; local `cactus.Mirage()` worked cleanly offline.

---

## Run 12 - Phase 9: Retry, Session Title, Credentials, Image Offload & Auto-Mirage (2026-12-21)

Bounded exponential backoff (`0.5s → 10s`, `10%` jitter, `Retry-After`), unified local credentials, automatic session titles, and compaction image offload.

### 1. Automated Suite

- `python -m pytest micro-harness/tests -v`: **`35 passed in 1.78s`**
  - Added `test_credential_precedence`, `test_session_title_and_runtime_emission`, `test_retry_policy_helpers`, `test_image_offload_and_stream_error_handling`.
- `Runtime.stream()` now cleanly emits durable `error` + `run.end` events when a pre-run hook (like `mirage.process()`) raises.
- `MiragePipeline` auto-detects local `cactus.Mirage()` when `processor` is omitted and `cactus` is installed.

---

## Run 13 - Phase 10: Goals, Approval Gate, Ask User, Plan Mode & Timeout Policy (2026-12-21)

- `python -m pytest micro-harness/tests -v`: **`38 passed in 1.71s`**
  - Added `test_goal_store_and_tools`, `test_approval_gate_and_ask_user`, `test_plan_mode_and_timeout_policy`.

---

## Run 14 - Phase 11: Web Tools (SSRF Guard), Cross-Session FTS5 Search & MCP Resources (2026-12-21)

- `python -m pytest micro-harness/tests -v`: **`41 passed in 1.88s`**
  - Added `test_ssrf_guard_and_html_to_text`, `test_web_search_and_mcp_resources`, `test_cross_session_fts5_search_and_http_endpoint`.

---

## Run 15 - Phase 12: Config Loader, Feedback-Only Telemetry, Projection Cache & Checkpoints (2026-12-21)

- `python -m pytest micro-harness/tests -v`: **`44 passed in 2.10s`**
  - Added `test_config_json_and_toml`, `test_telemetry_opt_in_and_disable_env`, `test_projection_cache_throttle_and_checkpoints`.
- Cold import (`import harness`): **`4.83 ms`** (`dependencies = []`)
- All 12 phases complete and committed on `master`.
















---

## Run 16 - Resource Usage Recorder & Baseline (`benchmarks/baseline.json`, 2026-12-21)

Added zero-dependency cross-platform resource profiler (`src/harness/core/resources.py`) and regression runner (`benchmarks/resource_bench.py`) tracking wall time, CPU time, OS RSS / peak working set (Windows `psapi.GetProcessMemoryInfo` / `kernel32.GetProcessTimes`, POSIX `/proc` / `resource`), optional `tracemalloc` peak Python heap, TTFT, tok/s, and tool calls.

Reproduce / compare:
```powershell
python benchmarks/resource_bench.py --save benchmarks/baseline.json --markdown
python benchmarks/resource_bench.py --compare benchmarks/baseline.json
```

| Benchmark | Wall (ms) | CPU (ms) | RSS (KB) | RSS Δ (KB) | Peak Py (KB) | TTFT (ms) | Tok/s |
|---|---:|---:|---:|---:|---:|---:|---:|
| `cold_import` | 22.05 | 15.62 | 36104.0 | +0.0 | 545.1 | 0.0 | 0.0 |
| `catalog.load_10k_lookups` | 82.37 | 15.62 | 33724.0 | +2272.0 | 1271.3 | 0.0 | 0.0 |
| `memory.l1_1000_appends` | 257.79 | 203.12 | 34608.0 | +532.0 | 39.3 | 0.0 | 0.0 |
| `memory.l2_500_inserts` | 206.99 | 171.88 | 34880.0 | +272.0 | 34.3 | 0.0 | 0.0 |
| `memory.l2_100_fts_queries` | 40.76 | 31.25 | 35028.0 | +148.0 | 26.4 | 0.0 | 0.0 |
| `memory.l3_100_bfs_queries` | 73.79 | 62.50 | 35164.0 | +12.0 | 31.8 | 0.0 | 0.0 |
| `tools.spill_100kb` | 2.81 | 0.00 | 35584.0 | +228.0 | 333.8 | 0.0 | 0.0 |
| `swarm.spawn_2000_agents` | 38.53 | 0.00 | 36684.0 | +1860.0 | 789.4 | 0.0 | 0.0 |
| `agent.run` | 6.06 | 0.00 | 36324.0 | +160.0 | 158.5 | 4.5 | 329.8 |
| `runtime.mock_100_turns` | 536.87 | 343.75 | 40400.0 | +4292.0 | 1577.8 | 0.0 | 0.0 |

- Unit tests: `pytest tests/test_resources.py -v` -> **`4 passed in 0.42s`**
- Biggest optimization targets from baseline:
  1. `runtime.mock_100_turns` (`4,292 KB` RSS delta, `1,577.8 KB` peak Py) - likely session message list / context window copies per turn.
  2. `catalog.load_10k_lookups` (`1,271.3 KB` peak Py) - lazy per-provider model parsing instead of loading all 1,708 models on first `provider_count()`.
  3. `memory.l1_1000_appends` (`257.8 ms` wall) - optional batched commit mode for bulk writes.


---

## Run 17 - SQLite Batching, Catalog Dedup & Tool Schema Cache (2026-12-21)

Applied three surgical optimizations:
1. `src/harness/memory/manager.py`: Added `PRAGMA temp_store = MEMORY; PRAGMA cache_size = -16384;`, reentrant `batch()` context manager, and `_maybe_commit()` across all writes.
2. `src/harness/providers/catalog.py`: Cached `_PROVIDER_IDS` and popped parsed entries out of `_RAW_CACHE` to avoid holding duplicate provider dicts in RAM.
3. `src/harness/tools/registry.py`: Cached serialized OpenAI tool schemas (`_schemas_cache`), invalidated only on `register()` / disposer removal.

| Benchmark | Wall (ms) | CPU (ms) | RSS (KB) | RSS Δ (KB) | Peak Py (KB) | TTFT (ms) | Tok/s |
|---|---:|---:|---:|---:|---:|---:|---:|
| `cold_import` | 8.50 | 15.62 | 36224.0 | +0.0 | 545.1 | 0.0 | 0.0 |
| `catalog.load_10k_lookups` | 22.09 | 31.25 | 33840.0 | +2192.0 | 1271.0 | 0.0 | 0.0 |
| `memory.l1_1000_appends` | 171.36 | 78.12 | 34788.0 | +252.0 | 39.3 | 0.0 | 0.0 |
| `memory.l1_1000_batched` | 21.49 | 31.25 | 35028.0 | +240.0 | 33.5 | 0.0 | 0.0 |
| `memory.l2_500_inserts` | 94.98 | 78.12 | 35340.0 | +312.0 | 32.0 | 0.0 | 0.0 |
| `memory.l2_100_fts_queries` | 28.78 | 0.00 | 35548.0 | +204.0 | 26.6 | 0.0 | 0.0 |
| `memory.l3_100_bfs_queries` | 42.50 | 46.88 | 35660.0 | +16.0 | 31.9 | 0.0 | 0.0 |
| `tools.spill_100kb` | 2.01 | 0.00 | 36096.0 | +288.0 | 333.8 | 0.0 | 0.0 |
| `swarm.spawn_2000_agents` | 22.52 | 15.62 | 36720.0 | +1952.0 | 789.4 | 0.0 | 0.0 |
| `agent.run` | 1.28 | 15.62 | 36412.0 | +96.0 | 158.5 | 0.5 | 1567.3 |
| `runtime.mock_100_turns` | 282.06 | 250.00 | 40344.0 | +4108.0 | 1570.8 | 0.0 | 0.0 |

- Tests: `pytest tests -q` -> **`49 passed in 1.48s`**
- Key win: `with mm.batch():` appends 1,000 L1 turns in **`21.49 ms`** (~`8x` faster than unbatched `171.36 ms`).


---

## Run 18 - Live Async Fork/Join Subagent Delegation (2026-12-22)

Added non-blocking parent-initiated delegation (`src/harness/swarm/delegation.py` -> `SubagentDelegator`) providing `spawn_subagent`, `check_subagent`, and `wait_for_subagent` tools backed by `asyncio.Semaphore` and `LogicalAgentRegistry`, emitting durable `subagent.spawned`, `subagent.completed`, and `subagent.waited` events.

- Unit test: `tests/test_delegation.py` -> **`1 passed in 0.36s`** (proves `child_start < parent_work_start < child_done` overlap and real `waited_ms`).
- Live test: `benchmarks/live_delegation_test.py` on `nvidia:qwen/qwen4-35b-a3b` -> **`status=completed`, `steps=3`, `error=None`**
  - `32,144.8 ms`: parent invoked `spawn_subagent` (`sub_ddce4faaafad`) and `read_baseline_summary` in parallel.
  - `32,154.0 ms`: both returned in `9.2 ms` (non-blocking fork).
  - `40,843.5 ms`: child `sub_code-inspector` ran concurrently and called `inspect_resources_source` (`4,500` chars).
  - `41,266.9 ms`: parent called `wait_for_subagent("sub_ddce4faaafad")` and waited.
  - `93,941.9 ms`: child completed (`61,796.9 ms`, `2,558` tokens).
  - `93,942.1 ms`: `subagent.waited` fired with **`waited_ms=52,675.1`**.
  - Parent synthesized both dependent outputs cleanly (`4,033` tokens total).


---

## Run 19 - Lowest-Resource Pass & Minimum Specs (2026-12-22)

Optimizations applied after `tracemalloc` profiling:
1. `src/harness/memory/manager.py`: Skip `json.dumps` / `json.loads` when `tool_calls` is empty (`"[]"`); construct `Message(...)` directly in `recent_session_messages()` without intermediate dicts.
2. `src/harness/core/types.py`: Fast empty-list/dict branches in `Message.from_dict()`.
3. `src/harness/core/runtime.py`: Lowered default `EventBus` ring buffer `max_event_history` from `2048` -> `512` (4x smaller idle replay footprint).

| Benchmark | Wall (ms) | CPU (ms) | RSS (KB) | RSS Δ (KB) | Peak Py (KB) | TTFT (ms) | Tok/s |
|---|---:|---:|---:|---:|---:|---:|---:|
| `cold_import` | 22.15 | 15.62 | 36216.0 | +0.0 | 545.1 | 0.0 | 0.0 |
| `catalog.load_10k_lookups` | 42.17 | 46.88 | 33892.0 | +2280.0 | 1270.4 | 0.0 | 0.0 |
| `memory.l1_1000_appends` | 337.80 | 234.38 | 34800.0 | +360.0 | 39.3 | 0.0 | 0.0 |
| `memory.l1_1000_batched` | 33.73 | 31.25 | 35004.0 | +200.0 | 33.5 | 0.0 | 0.0 |
| `memory.l2_500_inserts` | 160.64 | 109.38 | 35380.0 | +376.0 | 32.0 | 0.0 | 0.0 |
| `memory.l2_100_fts_queries` | 49.52 | 46.88 | 35576.0 | +196.0 | 26.6 | 0.0 | 0.0 |
| `memory.l3_100_bfs_queries` | 67.60 | 78.12 | 35712.0 | +16.0 | 31.9 | 0.0 | 0.0 |
| `tools.spill_100kb` | 2.71 | 0.00 | 36204.0 | +336.0 | 333.8 | 0.0 | 0.0 |
| `swarm.spawn_2000_agents` | 40.05 | 46.88 | 36928.0 | +2016.0 | 789.4 | 0.0 | 0.0 |
| `agent.run` | 1.73 | 0.00 | 35924.0 | +48.0 | 158.9 | 0.6 | 1158.1 |
| `runtime.mock_100_turns` | 399.89 | 312.50 | 40328.0 | +4516.0 | 1579.5 | 0.0 | 0.0 |

- Tests: `pytest tests -q` -> **`64 passed in 2.87s`**
- `runtime.mock_100_turns` peak Py trimmed from `1,608.6 KB` -> `1,579.5 KB` (`~40.3 MB` total RSS including CPython runtime).


---

## Run 20 - Live Docker Container 3-Tier Resource Benchmark (2026-12-22)

Live measurements via `docker stats --no-stream` against container `microharness` (`python:3.12-slim`, non-root, wheel `156.8 KB`, `256 MiB` limit, full 20-tool runtime + `SOUL.md` + `personality.yaml` + `UserAdaptationEngine` + `HotReloader` + SQLite WAL) on `nvidia:qwen/qwen4-35b-a3b`.

| Tier | Workload | Peak CPU % | Peak RAM / Limit | RAM % | PIDs | Latency / Result |
|---|---|---:|---:|---:|---:|---|
| **Minimal** | Idle + 20 REST calls (`/health`, `/settings`, `/extensions`, `/providers` × 5) | `0.00%` | `33.93 MiB / 256 MiB` | `13.26%` | `1` | `232.7 ms` total (`11.6 ms`/call) |
| **Normal** | 1 live SSE prompt (`4,476` tokens: `4,387 in / 89 out`) | `0.00%` (steady) | `44.31 MiB / 256 MiB` | `17.31%` | `1` | `11,754.2 ms` wall, `6,537.8 ms` TTFT (`completed`) |
| **High** | 5 concurrent live SSE sessions (`23,874` total tokens) | `6.42%` | `46.29 MiB / 256 MiB` | `18.08%` | `6` peak -> `1` | `15,093.9 ms` total wall, `5/5 completed`, fastest `2,351.7 ms` (min TTFT `828.8 ms`) |

- **Idle-to-5-concurrent RAM growth**: only **`+1.98 MiB`** from Normal (`44.31 MiB`) to High (`46.29 MiB`) - **`~0.4 MiB` per additional active live session**.
- **Net I/O (total across all 3 tiers)**: `423 kB` in / `531 kB` out.
- **Block I/O (total)**: `25.6 MB` read / `1.49 MB` write.


---

## Run 21 - Head-to-Head: ZeroHarness v0.4.18 vs Claude Code (`waymap` Audit, Multi-Turn Edit, & Live 3-Subagent Resource Profiling) (2027-01-01)

Real-world head-to-head comparison on `waymap` (external security scanner repo) and `agentic_harness` (3 parallel subagents over `codex`, `opencode`, `PraisonAI`). ZeroHarness ran `nvidia:nvidia/nemotron-3-nano-omni-30b-a3b-reasoning`; Claude Code ran its standard CLI.

### 1. Turn 1: Read-Only Repository Audit (`waymap`)

| Metric | **ZeroHarness v0.4.18** | **Claude Code** |
|---|---:|---:|
| **Step 1 `input_tokens`** (System + Tool schemas) | **9,995** (**3.0x leaner**) | 29,490 |
| **Total Steps** | **10** | **10** |
| **Total Tool Calls** | **9** (`3 grep_text`, `6 read_file`) | **9** (`1 Glob`, `8 Read`) |
| **Total `input_tokens`** | **313,576** (**40% less**) | 519,985 |
| **Cached `input_tokens`** | 263,872 (`84.2%`) | 455,280 (`87.6%`) |
| **Total `output_tokens`** | 7,004 | **3,153** |

- **Prompt batching impact:** Adding explicit chunk-reading (`150-300` lines / `read_files`) and `grep_text` pattern-combining rules to `DEFAULT_SYSTEM_PROMPT` cut ZeroHarness from an earlier `26` steps / `953,044` tokens down to `10` steps / `313,576` tokens (`-67%`).

### 2. Turn 2: Multi-File Edit + `py_compile` Verification (`waymap`)

| Metric | **ZeroHarness v0.4.18** | **Claude Code** |
|---|---:|---:|
| **Outcome** | **Completed** (`py_compile` passed) | **Failed** (hit output token limit twice, blank final output) |
| **Total Steps** | **6** | 95 (`31 + 63 + 1`) |
| **Total Tool Calls** | **5** (`3 edit_file`, `2 py_compile`) | 92 (`EnterWorktree`/`ExitWorktree`, `sed -i`, `hexdump`, `od`) |
| **Total `input_tokens`** | **353,372** (**30x fewer**) | 10,565,130 |
| **Total `output_tokens`** | **5,083** | 76,514 |

### 3. Live Process & RAM Profiling (3 Parallel Read-Only Subagents)

| Runtime | Processes | Working Set (RAM) | Private RAM | Threads | Handles | CPU % |
|---|---:|---:|---:|---:|---:|---:|
| **ZeroHarness Core + 3 Subagents** (`harness.cli web`) | **1** | **58.9 MB** | 83.5 MB | **9** | 332 | 3.32% |
| **Claude Code (1 active session + PTY host)** | 2 | **345.2 MB** | 328.0 MB | 31 | 371 | 1.95% |
| **Claude Code CLI daemon + 3 sessions** | 7 | **1,007.2 MB** | 1,043.7 MB | 90 | 1,390 | - |

- **Core advantage:** ZeroHarness runs subagents as `asyncio` tasks inside one Python process (`58.9 MB` WS vs `345.2 MB` for a single Claude Code session).
- **Identified optimization:** With 3 `stdio` MCP connectors configured (`devto`, `instagram`, `alpaca`), `connect_mcp_servers` spawned `4 x 3 = 12` idle connector subprocesses (`286.6 MB` combined WS) while parent + 3 subagents ran concurrently; sharing/lazy-spawning MCP clients removes that overhead.
- **Test suite (`v0.4.18`):** `pytest -q` -> **`156 passed, 1 warning in 17.69s`**.
