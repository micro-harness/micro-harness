# ZeroHarness `v0.4.19` Reference Manual

Complete, living reference for CLI flags (`zeroharness web`, `zeroharness-server`), environment variables, HTTP/REST, SSE & WebSocket endpoints, Python API parameters, built-in tools (including `ask_secret`, non-blocking `ask_user`, `/plan`, `/connector`, and `web_search`), event types, identity config, and resource profiling.

Keep this file updated whenever a parameter, route, tool, or event changes.

---

## 1. CLI Commands & Flags

### SSE/REST Backend Server (`python -m harness.server`)
Source: `src/harness/server.py`

| Flag | Default | Description |
|---|---|---|
| `--host` | `127.0.0.1` | Bind host address |
| `--port` | `8765` | Bind TCP port |
| `--model` | `nvidia:qwen/qwen4-35b-a3b` | Default `provider:model` spec |
| `--storage` | `./.micro_harness_data` | Directory for `memory.db`, `mirage.db`, and `spill/` |
| `--workspace` | `cwd` | Workspace root enforced by permission modes |
| `--permission` | `workspace-write` | Default permission mode (`read-only`, `workspace-write`, `full-access`) |
| `--coding-tools` | `false` | Enables `fs`, `shell`, and `delegation` tools |
| `--mirage` | `false` | Forces all images through the Mirage perception pipeline |

Always enabled on `harness.server`: `time_context=True`, `agent_instructions=True`, `enable_todo=True`, `enable_web_tools=True`, `enable_goal_tools=True`, `repeat_guard=True`. Automatically loads `SOUL.md` and `personality.yaml` if present.

### TypeScript TUI (`node --experimental-strip-types tui/src/index.ts`) *(Discontinued - Cut off at v0.4.0)*
> **Discontinued:** The TUI is discontinued and cut off at `v0.4.0` (last updated version). Use `zeroharness web` instead.

Source: `tui/src/index.ts`

| Flag | Default | Description |
|---|---|---|
| `--url` | `http://127.0.0.1:8765` | Base URL of a running `micro-harness` SSE server |

### Resource Benchmark Runner (`python benchmarks/resource_bench.py`)
Source: `benchmarks/resource_bench.py`

| Flag | Default | Description |
|---|---|---|
| `--save <path>` | none | Save JSON benchmark snapshot (e.g. `benchmarks/baseline.json`) |
| `--compare <path>` | none | Compare current run against a saved baseline JSON |
| `--markdown` | `false` | Print Markdown table formatted for `benchmark.md` |
| `--live` | `false` | Include a live `nvidia:qwen/qwen4-35b-a3b` prompt run |
| `--threshold <pct>` | `10.0` | Regression threshold percentage for `--compare` |

---

## 2. Environment Variables

Loaded automatically from `micro-harness/.env` (gitignored) or process environment.

| Variable | Description |
|---|---|
| `NVIDIA_API_KEY` | API key for `nvidia:*` catalog models |
| `OPENAI_API_KEY` | API key for `openai:*` models |
| `ANTHROPIC_API_KEY` | API key for `anthropic:*` models |
| `GEMINI_API_KEY` / `GOOGLE_API_KEY` | API key for `google:*` models |
| `MICRO_HARNESS_API_TOKEN` | Optional bearer token protecting all REST/SSE endpoints except `/health` (16 MB max body limit) |
| `MICRO_HARNESS_TELEMETRY_DISABLED` | Set truthy to force-disable opt-in `TelemetryRecorder` |

Provider-specific env var names for all 225 built-in providers are returned by `GET /providers/{provider_id}`.

---

## 3. HTTP / REST & SSE Endpoints

Source: `src/harness/streaming/server.py` (`SSEServer`)

### `GET /health`
Returns server status and active model metadata.
```json
{
  "ok": true,
  "last_seq": 42,
  "model": "nvidia:qwen/qwen4-35b-a3b",
  "provider": "nvidia",
  "model_id": "qwen/qwen4-35b-a3b",
  "context_window": 1000000,
  "mirage_enabled": false,
  "time_context": true
}
```

### `GET /settings`
Returns current runtime settings (`model`, `provider`, `model_id`, `context_window`, `mirage_enabled`, `time_context`, `permission_mode`).

### `POST /settings`
Updates runtime settings dynamically.

| Body Field | Type | Description |
|---|---|---|
| `mirage_enabled` | `bool` | Force Mirage image pipeline ON (`true`) or AUTO (`false`) |
| `time_context` | `bool` | Enable or disable `time-context` injection |
| `genui_enabled` | `bool` | Enable or disable toggleable `FlowGraph` generative UI tool (`present_flow_graph` / `ui.present`) |
| `model` | `string` | Switch active default agent model (`provider:model`) |
| `provider` | `string` | Provider ID used when saving `api_key` |
| `api_key` | `string` | Sets the provider's primary env var in-process |

Returns `{ "ok": true, "model", "provider", "model_id", "context_window", "mirage_enabled", "time_context" }`.

### `GET /automations` / `POST /automations`
List or create scheduled OpenCode-style automations (`every` | `at` | `cron`, action `prompt` | `shell`).

### `GET /automations/{id}` / `DELETE /automations/{id}`
Read or permanently delete one automation.

### `POST /automations/{id}/pause` / `resume` / `run`
Pause, resume, or run an automation immediately without altering its schedule.

### `GET /presets`
Returns available permission mode presets (`read-only`, `workspace-write`, `full-access`).

### `GET /reload/status`
Returns hot-reload status: `plugins_dir`, active drop-in `plugins`, `watched_files`, and `last_errors`.

### `GET /adaptation`
Returns the learned `UserProfile` (`turns`, `avg_words`, `verbosity`, `formality`, `thinking_style`, `top_topics`, `preferences`, `corrections`).

### `POST /reload`
Hot-reloads any modified `src/harness/**/*.py` module, `SOUL.md`, `personality.yaml`, and all drop-in Python plugins under `<storage>/hot_plugins/*.py` without restarting the server. Body: `{ "force": true }`.

Plugins receive `runtime` and can add **completely new features live** using:
- `runtime.register_tool(spec)` - register a new callable agent tool immediately (returns disposer)
- `runtime.register_route(method, path, handler)` - expose a new HTTP endpoint on the running `SSEServer` (returns disposer)
- `runtime.plugins.hook(stage, fn)` - attach middleware (`agent/pre-step`, `tools/execute`) (returns disposer)
- `runtime.event_bus.subscribe(fn)` / `runtime.on_event(topic, agent)` - react to events or triggers

### `GET /extensions`
Returns installed plugins and MCP servers with their enabled/disabled states.
```json
{
  "plugins": [{ "name": "...", "format": "plugin-manifest|codex|antigravity|generic", "enabled": true, "skills": [], "mcp_servers": [], "source": "..." }],
  "mcps": [{ "name": "...", "transport": "stdio|http|sse", "enabled": true, "plugin": "", "command": "", "url": "" }]
}
```

### `POST /extensions/plugins/install`
Installs a plugin from a GitHub URL (auto-detecting standard `.claude-plugin`, `.codex-plugin`, Antigravity `plugin.json`, or generic layouts) or local directory. Body: `{ "github_url": "...", "name": "" }`.

### `POST /extensions/plugins/toggle`
Enables or disables an installed plugin (and its owned MCPs). Body: `{ "name": "...", "enabled": true|false }`.

### `POST /extensions/mcps/install`
Installs/configures an MCP server from a GitHub link, stdio command, or remote HTTP/SSE URL. Body: `{ "name": "...", "source": "", "command": "", "args": [], "url": "" }`.

### `POST /extensions/mcps/toggle`
Enables or disables an installed MCP server. Body: `{ "name": "...", "enabled": true|false }`.

### `GET /providers?q=<filter>`
Lists built-in provider IDs from the 225-provider catalog (up to 300) and which ones have API keys configured.

| Query Param | Description |
|---|---|
| `q` | Optional case-insensitive substring filter |

Returns `{ "total": 225, "providers": [...], "configured": [...] }`.

### `GET /models?q=<filter>`
Lists models from **configured** providers only (those with an API key set), marking the active model.
Returns `{ "active": "provider:model", "models": [{ "provider", "provider_name", "model_id", "model", "context_window", "active" }] }`.

### `GET /providers/{provider_id}`
Returns catalog metadata for a single provider: `id`, `name`, `base_url`, `env`, `transport`, `has_api_key`, `models` (up to 50). Returns `404` if unknown.

### `GET /sessions`
Lists persisted sessions ordered by `updated_at DESC`.
Returns `{ "sessions": [{ "session_id", "agent_id", "namespace", "summary", "created_at", "updated_at" }] }`.

### `GET /sessions/search?q=<query>`
Full-text FTS5 search across all persisted session messages.
Returns `{ "query": "...", "hits": [{ "session_id", "role", "snippet", "rank" }] }`.

### `GET /sessions/{session_id}/history`
Returns full resumable session state:
```json
{
  "session_id": "sess_...",
  "permission": { "mode": "workspace-write", "label": "Workspace Write", "approval": "...", "workspace_root": "...", "additional_writable_roots": [] },
  "messages": [{ "role": "user", "content": "..." }],
  "events": [{ "seq": 1, "type": "session.title", "run_id": "...", "agent_id": "...", "session_id": "...", "data": {}, "ts": 0.0 }]
}
```
Limits: `messages` up to 100 recent, `events` up to 500 chronological durable events.

### `POST /sessions/{session_id}/permission`
Sets the permission mode for a session (persisted as a durable `permission.mode` event).

| Body Field | Values |
|---|---|
| `mode` | `read-only` \| `workspace-write` \| `full-access` |

### `POST /sessions/{session_id}/thinking`
Sets thinking depth for a session.

| Body Field | Values |
|---|---|
| `depth` | `off` \| `low` \| `medium` \| `high` |

### `POST /runs/{run_id}/cancel`
Requests cooperative cancellation of an active run.
Returns `{ "run_id": "...", "cancelled": true }`.

### `GET /events` (SSE Stream)
Streams live `EventBus` frames (`text/event-stream`). Supports replay via `Last-Event-ID` header or `?since=<seq>` query param.

| Param / Header | Description |
|---|---|
| `Last-Event-ID` header | Replay events with `seq > Last-Event-ID` |
| `?since=<int>` | Alternative replay cursor |
| `?run_id=<id>` | Filter stream to a single run |

### `POST /runs/stream` (SSE Stream)
Starts an agent run and streams its `StreamEvent` frames immediately.

| Body Field | Type | Description |
|---|---|---|
| `prompt` | `string` | User prompt |
| `session_id` | `string` (optional) | Session ID to continue/create |
| `agent_id` | `string` (optional) | Registered agent ID (falls back to server default agent) |
| `run_id` | `string` (optional) | Custom run ID |
| `images` | `array` (optional) | Paths (`"C:/..."`), `{ "path": "..." }`, or `{ "data_base64": "...", "mime_type": "...", "filename": "..." }` |

---

## 4. Stream Event Types

Each SSE frame carries `{ "seq", "type", "run_id", "agent_id", "session_id", "data", "ts" }`.

| Event Type | Durable | Key `data` Fields |
|---|---|---|
| `session.title` | Yes | `title` |
| `run.start` | Yes | `prompt`, `architecture` |
| `step.start` | Yes | `step` |
| `step.end` | Yes | `step`, `usage` |
| `thinking.delta` | No | `delta` |
| `token.delta` | No | `delta` |
| `tool.call` | Yes | `step`, `call_id`, `name`, `args` |
| `tool.result` | Yes | `step`, `call_id`, `name`, `ok`, `content`, `error`, `spill_ref`, `truncated` |
| `context.injection` | Yes | `source` (`time-context`, `agent-instructions`, `mirage`, `repeat-tool-reminder`, `subagent-result`), `form`, ... |
| `todo.updated` | Yes | `todos` |
| `ui.present` | Yes | `component` (`"FlowGraph"`), `title`, `layout`, `nodes`, `edges` |
| `goal.updated` | Yes | goal record fields |
| `permission.mode` | Yes | `mode`, `label`, `approval` |
| `subagent.spawned` | Yes | `task_id`, `label`, `role`, `task_preview` |
| `subagent.completed` | Yes | `task_id`, `label`, `status`, `elapsed_ms`, `usage` |
| `subagent.waited` | Yes | `task_id`, `status`, `waited_ms`, `total_elapsed_ms` |
| `memory.recalled` | No | retrieval stats |
| `error` | Yes | `error` |
| `run.end` | Yes | `status`, `steps`, `output`, `usage`, `error` |

---

## 5. Python Core Parameters

### `Runtime(...)` (`src/harness/core/runtime.py`)

| Parameter | Default | Description |
|---|---|---|
| `storage` | `None` | Directory for persistent SQLite (`memory.db`, `mirage.db`) & `spill/` |
| `spill_dir` | `<storage>/spill` | Directory for spilled large tool outputs |
| `spill_threshold_bytes` | `16_384` | Output size threshold before spilling to disk |
| `max_event_history` | `2048` | Bounded in-memory `EventBus` replay ring size |
| `permission_mode` | `"workspace-write"` | Default permission mode |
| `workspace_root` | `cwd` | Root path for sandboxed writes |
| `time_context` | `False` | Inject time, timezone, and elapsed duration |
| `time_zone` | `None` | Override timezone for `time-context` |
| `time_refresh_interval_ms` | `600_000` | Refresh cadence for `time-context` |
| `agent_instructions` | `False` | Auto-discover & inject `AGENTS.md` / `CLAUDE.md` |
| `agent_instructions_max_bytes` | `65_536` | Byte cap on injected instruction files |
| `enable_todo` | `False` | Register `todo_write` and `todo_read` |
| `enable_coding_tools` | `False` | Register `fs` tools (`read_file`, `write_file`, `edit_file`, `glob_files`, `grep_text`) and `run_shell` |
| `enable_web_tools` | `False` | Register SSRF-guarded `web_fetch` |
| `enable_goal_tools` | `False` | Register `update_goal` and `get_goal` |
| `enable_delegation` | `False` | Register `spawn_subagent`, `check_subagent`, `wait_for_subagent` with auto pre-step steering |
| `enable_extensions` | `False` | Register `install_plugin`, `toggle_plugin`, `list_plugins`, `install_mcp`, `toggle_mcp`, `list_mcps` |
| `enable_hot_reload` | `False` | Auto-reload `SOUL.md`, `personality.yaml`, `prompts.py`, and `<storage>/hot_plugins/*.py` on change; registers `reload_runtime` tool |
| `enable_adaptation` | `False` | Self-learning `UserAdaptationEngine` adapting tone, verbosity, thinking style, topics, preferences, and corrections after 2+ turns |
| `enable_genui` | `False` | Register `present_flow_graph` tool emitting durable `ui.present` FlowGraph events (compatible with `@assistant-ui/react`) |
| `enable_automations` | `False` | Register 6 OpenCode-style `automation_*` tools persisted in `<storage>/automations.json` (zero overhead when off) |
| `repeat_guard` | `False` | Detect and inject reminder on repeated tool calls |
| `repeat_guard_thresholds` | `(3, 5, 8)` | Consecutive-call counts triggering reminders |
| `mirage_enabled` | `False` | Force all images through Mirage pipeline |
| `mirage_processor` | `None` | Custom image processor callable |

### `Agent(...)` (`src/harness/core/agent.py`)

| Field | Default | Description |
|---|---|---|
| `id` | `"default"` | Logical agent identity (used for memory namespace scoping) |
| `model` | `"mock:default"` | `"provider:model"` string or provider object (`MockProvider`) |
| `instructions` | `""` | System instructions (compose with `DEFAULT_SYSTEM_PROMPT` + `SOUL.md`) |
| `architecture` | `"react"` | Execution loop (`"react"` default) |
| `tools` | `()` | Tuple of `@tool` callables or `ToolSpec` objects |
| `memory` | `"persistent"` | Memory mode |
| `budget` | `Budget()` | Step/token/cost limits |
| `metadata` | `{}` | Arbitrary user metadata |

---

## 6. Built-in 14-Tool Set

| Tool | Access | Key Params | Description |
|---|---|---|---|
| `read_file` | `read` | `path`, `start_line`, `end_line` | Read file contents |
| `write_file` | `write` | `path`, `content` | Create or overwrite file |
| `edit_file` | `write` | `path`, `target`, `replacement` | Exact text replacement in file |
| `glob_files` | `read` | `pattern` | Match files by glob |
| `grep_text` | `read` | `pattern`, `path` | Regex search across files |
| `run_shell` | `execute` | `command`, `timeout` | Run shell command inside workspace |
| `web_fetch` | `read` | `url` | SSRF-guarded HTTP(S) fetch to readable text |
| `todo_write` | `write` | `todos` | Update session checklist |
| `todo_read` | `read` | none | Read session checklist |
| `update_goal` | `write` | goal fields | Create/update persistent session goal |
| `get_goal` | `read` | none | Read active session goal |
| `spawn_subagent` | `execute` | `task`, `role`, `label` | Non-blocking fork of a child agent; returns `task_id` immediately |
| `check_subagent` | `read` | `task_id` | Non-blocking status/result check |
| `wait_for_subagent` | `read` | `task_id`, `timeout_seconds` | Wait for child completion and return output |
| `install_plugin` | `write` | `github_url`, `name` | Install standard manifest, Codex, Antigravity, or generic plugin from GitHub URL |
| `toggle_plugin` | `write` | `name`, `enabled` | Enable or disable an installed plugin (and its owned MCPs) |
| `list_plugins` | `read` | none | List installed plugins, formats, skills, MCPs, and states |
| `install_mcp` | `write` | `name`, `source`, `command`, `args`, `url` | Install/configure MCP server from GitHub URL, stdio command, or remote URL |
| `toggle_mcp` | `write` | `name`, `enabled` | Enable or disable an installed MCP server |
| `list_mcps` | `read` | none | List installed MCP servers and states |
| `reload_runtime` | `execute` | `force` | Hot-reload `SOUL.md`, `personality.yaml`, `prompts.py`, and `<storage>/hot_plugins/*.py` without restarting |
| `present_flow_graph` | `read` | `title`, `nodes_json`, `edges_json`, `layout` | Toggleable (`enable_genui=True`): emit validated `FlowGraph` spec via durable `ui.present` event |
| `automation_create` | `write` | `name`, `trigger_json`, `action_json` | Create `every` / `at` / `cron` automation (`prompt` or `shell`) |
| `automation_list` | `read` | none | List automations with schedule, status, and run count |
| `automation_pause` | `write` | `automation_id` | Pause an automation |
| `automation_resume` | `write` | `automation_id` | Resume a paused automation |
| `automation_delete` | `write` | `automation_id` | Delete an automation |
| `automation_run_now` | `execute` | `automation_id` | Run an automation immediately without changing schedule |

---

## 7. Subagent Delegation & Steering (`src/harness/swarm/delegation.py`)

```python
from harness.swarm import SubagentDelegator

delegator = SubagentDelegator(
    runtime,
    default_model="nvidia:qwen/qwen4-35b-a3b",
    max_concurrency=8,
    child_tools=(),
    soul_profile=load_soul(),
)
unhook = delegator.attach(runtime, parent_session_id=sid)
```

- **Mid-run steering**: Finished subagent results are queued in `_pending_completions` and automatically injected as `<subagent_completion ...>...</subagent_completion>` before the parent's next LLM step via `agent/pre-step`.
- **Post-turn pickup**: If a child completes after the parent ends its turn, the result stays queued and is injected on the parent's next turn.
- **Child isolation**: `_IN_CHILD_SUBAGENT` `ContextVar` prevents steering sibling children.
- **Exactly-once**: Reading via `wait_for_subagent`, `check_subagent`, or steering marks `task_id` delivered.

---

## 8. Memory Engine (`src/harness/memory/manager.py`)

- `MemoryManager(db_path=":memory:")` (SQLite WAL, `temp_store=MEMORY`, `cache_size=-16384`).
- `with mm.batch():` coalesces multiple writes into a single SQLite transaction (~8x faster for bulk L1 appends; rolls back on exception).
- `mm.session_events(session_id=..., limit=500)` returns chronological durable events.
- `mm.search_sessions(query, limit=10)` runs FTS5 BM25 search across all persisted session messages.
- `mm.export(dir_path)` / `mm.import_from(dir_path)` for versioned JSONL memory portability.

---

## 9. Identity & Personality (`SOUL.md`, `personality.yaml`, `src/harness/core/soul.py`)

- `load_soul(soul_path=None, personality_path=None, search_dirs=()) -> SoulProfile | None`
- `render_soul_block(profile, *, role=None) -> str`
- `compose_system_prompt(base_prompt, profile, *, role=None) -> str`
- `parse_simple_yaml(text) -> dict[str, Any]` (zero-dep nested YAML parser; preserves literal `"none"` string).
- Built-in role overlays in `personality.yaml`: `coding`, `research`, `security`, `analyst`.

---

## 10. Resource Usage Profiler (`src/harness/core/resources.py`)

- `sample_process_resources(*, include_tracemalloc=False) -> ProcessSnapshot`
- `ResourceRecorder(enabled=True, max_records=1024, track_python_alloc=False, jsonl_path=None)`
  - `with rec.span("name"):` measures wall ms, CPU ms, RSS KB, RSS Δ KB, peak working set KB, peak Python heap KB.
  - `unsub = rec.attach(runtime.event_bus)` tracks per-run TTFT, tok/s, token usage, and tool calls automatically.
  - `rec.write_jsonl(path)`, `rec.summary()`, `rec.to_markdown()`.

---

## 11. TypeScript TUI Shortcuts & Slash Commands (`tui/src/app.ts`) *(Discontinued - Cut off at v0.4.0)*
> **Discontinued:** The TUI is discontinued and cut off at `v0.4.0` (last updated version). Use `zeroharness web` instead.

| Shortcut | Action |
|---|---|
| `Enter` / `Shift+Enter` | Send prompt / insert newline |
| `Ctrl+P` / `F1` | Command palette |
| `Ctrl+S` | Sessions picker (replays durable events & sidebar metrics) |
| `Ctrl+M` | Permission mode picker |
| `Ctrl+T` | Thinking depth picker |
| `Ctrl+G` | Settings panel (Mirage, Time Context, Providers) |
| `Ctrl+O` | Expand/collapse latest `Working` block |
| `Ctrl+F` | Media Explorer (includes OneDrive & Screenshots shortcuts) |
| `Ctrl+Y` | Attach image from Windows clipboard |
| `Ctrl+N` / `Ctrl+L` | New session / clear transcript |
| `Esc` / `Ctrl+C` | Close modal or cancel active run |
| Mouse click on `▸` / `▾` | Independently toggle `Working`, `Thinking`, `Tool Calls`, `Context Injections`, `Other` |
| Mouse wheel / `PgUp` / `PgDn` | Scroll transcript or modal list |

Slash commands: `/settings`, `/image`, `/attach`, `/unattach`, `/permission`, `/thinking`, `/sessions`, `/providers`, `/search`, `/new`, `/clear`, `/cancel`, `/help`, `/exit`.
