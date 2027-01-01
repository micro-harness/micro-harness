# ZeroHarness `v0.4.19` Developer Cookbook

Micro recipes + deep integration guide for `zeroharness` (`micro-harness`).
Zero Python runtime dependencies (`dependencies = []`, `requires-python = ">=3.11"`), pre-built Web UI (`zeroharness web`), on-demand `/connector` MCPs, `/plan` mode, `ask_secret`, and non-blocking `ask_user`.

---

## Quick Start (Micro Guide)

### 1. Run a Single Agent
```python
import asyncio
from harness import Agent, DEFAULT_SYSTEM_PROMPT, Runtime

async def main():
    rt = Runtime(storage="./data")
    agent = Agent(
        id="dev",
        model="nvidia:qwen/qwen4-35b-a3b",  # or any catalog provider
        instructions=DEFAULT_SYSTEM_PROMPT,
    )
    res = await rt.run(agent, "Explain SQLite WAL in one sentence.", session_id="s1")
    print(res.output, res.usage.to_dict())
    rt.close()

asyncio.run(main())
```

### 2. Inspect the Built-in Provider Catalog
```python
from harness import get_provider, list_providers

print(len(list_providers()))          # 225
p = get_provider("nvidia")
print(p.base_url, p.transport, p.env) # https://integrate.api.nvidia.com/v1 openai_compat ('NVIDIA_API_KEY',)
```
Custom or self-hosted endpoints:
```python
from harness.providers import resolve_model_provider
model = resolve_model_provider("openai:my-model", api_key="sk-...", base_url="http://127.0.0.1:8080/v1")
```
Wire transports are selected automatically by `profile.transport`:
- `openai_compat` (~200+ providers, incremental SSE + `stream_options.include_usage=true`)
- `anthropic` (native `/v1/messages`, `x-api-key` vs. `Authorization: Bearer` for `sk-ant-oat*`)
- `google` (native `streamGenerateContent?alt=sse`)

### 3. Tools, Spill-to-Disk & Permissions
```python
from harness import Agent, Runtime, tool

@tool(access="read")
def get_version() -> str:
    return "0.1.0"

@tool(access="write")
def write_note(path: str, content: str) -> str:
    from pathlib import Path
    Path(path).write_text(content, encoding="utf-8")
    return f"saved:{path}"

rt = Runtime(
    storage="./data",
    workspace_root="./my_project",
    permission_mode="workspace-write",  # "read-only" | "workspace-write" | "full-access"
    enable_coding_tools=True,           # read_file, write_file, edit_file, glob_files, grep_text, run_shell
    spill_threshold_bytes=16_384,       # large outputs spill to disk (spill://...)
)
agent = Agent(id="coder", model="nvidia:qwen/qwen4-35b-a3b", tools=(get_version, write_note))
```
Switch permission mode per session (emits durable `permission.mode` event; replays across restarts):
```python
await rt.set_permission_mode("s1", "read-only")
await rt.set_permission_mode("s1", "full-access")
print(rt.list_permission_presets())
```
Grant a temporary extra writable directory inside `workspace-write`:
```python
dispose = rt.get_permission_policy("s1").register_writable_root("./shared_out")
# ...
dispose()  # revokes immediately
```

### 4. Built-in Context Injections (`context.injection` Events)
Enable Standard-mode context plugins directly on `Runtime`:
```python
rt = Runtime(
    storage="./data",
    workspace_root="./my_project",
    time_context=True,              # Time awareness (refresh_interval_ms=600_000 default; 0 = every step)
    time_refresh_interval_ms=0,
    agent_instructions=True,        # Loads AGENTS.md / CLAUDE.md + local overlays (max_bytes=65_536)
    enable_todo=True,               # Registers todo_write / todo_read -> emits todo.updated
    repeat_guard=True,              # RepeatToolGuard -> warns at (3, 5, 8) identical calls
)
```
Pass a request-local client time zone per call:
```python
res = await rt.run(agent, "Schedule standup for 9am tomorrow", session_id="s1", client_time_zone="Asia/Kolkata")
```

### 5. Live Streaming (In-Process & SSE Backend)
```python
async for ev in rt.stream(agent, "Summarize this repo", session_id="s1"):
    if ev.type == "thinking.delta":
        ...
    elif ev.type == "token.delta":
        print(ev.data["delta"], end="", flush=True)
    elif ev.type == "context.injection":
        print(f"\n[context-injection · {ev.data['source']}]")
    elif ev.type == "todo.updated":
        print("\n[todo]", ev.data["todos"])
    elif ev.type == "run.end":
        print("\nusage:", ev.data["usage"])
```

---

## Deep Integration Guide

### 1. Drop-in SSE / REST Backend (Web UIs & TUIs)
```python
import asyncio
from harness import Agent, DEFAULT_SYSTEM_PROMPT, Runtime
from harness.streaming import SSEServer

async def serve():
    rt = Runtime(storage="./data", time_context=True, agent_instructions=True, enable_todo=True)
    agent = Agent(id="web", model="nvidia:qwen/qwen4-35b-a3b", instructions=DEFAULT_SYSTEM_PROMPT)
    srv = SSEServer(rt, host="127.0.0.1", port=8765, default_agent=agent)
    host, port = await srv.start()
    print(f"Serving micro-harness on http://{host}:{port}")
    await asyncio.Event().wait()

asyncio.run(serve())
```
HTTP endpoints:

| Method & Path | Purpose |
|---|---|
| `GET /health` | Readiness + `last_seq` |
| `GET /presets` | `Read Only`, `Workspace Write`, `Full access` metadata |
| `GET /providers?q=nvidia` | Search the built-in provider catalog |
| `GET /sessions` | List persisted sessions |
| `GET /sessions/{id}/history` | Hydrate messages + active permission policy |
| `POST /sessions/{id}/permission` | Body `{"mode": "read-only"}` |
| `GET /events?since=0&run_id=...` | Live SSE feed with `Last-Event-ID` replay |
| `POST /runs/stream` | Body `{"prompt": "...", "session_id": "...", "agent_id": "..."}` → SSE |
| `POST /runs/{run_id}/cancel` | Cancel an active run |

SSE frame format:
```text
id: 14
event: context.injection
data: {"seq":14,"type":"context.injection","run_id":"run_...","agent_id":"web","session_id":"s1","data":{"source":"time-context","form":"snapshot","supersedes_earlier":true,"sections":[...]},"ts":...}
```

### 2. Hierarchical Memory (L0-L4), Forgetting & Portability
```python
sc = rt.memory.scope(agent_id="dev", session_id="s1", shared_namespaces=("project:acme",))
e1 = sc.upsert_entity("AcmeAPI", entity_type="service", attributes={"runtime": "Python"})
e2 = sc.upsert_entity("SQLiteFTS5", entity_type="database")
sc.add_relation(e1, "USES", e2)
sc.record_episode(kind="decision", summary="Adopted SQLite FTS5", outcome="1.8ms search")

# Soft/hard forgetting
sc.forget(entity_name="AcmeAPI", hard=False)
sc.forget(entity_name="AcmeAPI", hard=True)

# Export / import across runtimes
rt.memory.export("./backup_mem")
rt2 = Runtime(storage="./new_data")
rt2.memory.import_from("./backup_mem")

# Fork a session at a specific message count
fork_id = rt.fork_session("s1", up_to_count=6)
```

### 3. Consolidation, Compaction & Proactive Triggers
```python
from harness.core import ContextCompactor
from harness.providers import resolve_model_provider

# Token-meter compaction on agent/pre-step waterfall
compactor = ContextCompactor(max_tokens=4_000, keep_recent=6)
dispose_comp = compactor.attach(rt.plugins)

# Rule-based consolidation (0 LLM calls) or LLM-assisted (max_tokens=1536)
rep = await rt.consolidate(agent, session_id="s1")
rep_llm = await rt.consolidate(agent, session_id="s1", provider=resolve_model_provider("nvidia:qwen/qwen4-35b-a3b"))

# Proactive event-driven trigger
async def on_pr(runtime, ag, ev):
    return await runtime.run(ag, f"Review PR #{ev['pr']}", event=ev)

dispose_trig = rt.on_event("pr_opened", agent, on_pr)
await rt.emit_trigger("pr_opened", {"pr": 42})
```

### 4. `mirage` Image Handling Pipeline (Toggleable + Cached)
Routing policy:
1. `mirage_enabled=True` → **always** process through `MiragePipeline`.
2. `mirage_enabled=False` + vision-capable model (`catalog.json`) → send image **directly** (`Message.images`).
3. `mirage_enabled=False` + non-vision model → **auto-fallback** to `MiragePipeline`.

Same image bytes produce the same SHA-256 `image_id` (`img_<12hex>`), cached in RAM + SQLite (`mirage.db`) so it is **never processed twice**.

```python
from harness import ImageInput, Runtime

def my_mirage(data: bytes, mime: str, image_id: str) -> str:
    # plug in cactus.Mirage().describe(...), local OCR, or any vision model
    return f"OCR result for {image_id}"

rt = Runtime(storage="./data", mirage_enabled=False, mirage_processor=my_mirage)
img = ImageInput.from_path("screenshot.png")
res = await rt.run(agent, "What error is shown?", session_id="s1", images=[img])
# Toggle at runtime:
rt.set_mirage_enabled(True)
```

### 5. Lightweight Logical `Swarm` (DAG + CAS `TaskBoard`)
```python
from harness import Agent, Runtime, Swarm
from harness.swarm import TaskNode

rt = Runtime(storage="./data")
swarm = Swarm(rt, max_concurrency=16, max_agents=10_000)
worker = Agent(id="specialist", model="nvidia:qwen/qwen4-35b-a3b", instructions="Be concise.")
swarm.register_agent(worker)
swarm.send_message("lead", "specialist", "Focus on latency.")

result = await swarm.run_dag([
    TaskNode(id="mem", title="memory", prompt="Summarize FTS5 benefits."),
    TaskNode(id="sse", title="sse", prompt="Summarize SSE benefits."),
    TaskNode(id="synth", title="synthesizer", prompt="Combine both.", depends_on=("mem", "sse")),
], default_agent=worker)

print(result.results["synth"], result.peak_concurrency)
```

### 6. Effect-Based Plugins & Waterfall Hooks
Every registration returns a `Disposer` callable:
```python
async def audit_tool(call, nxt):
    print("calling:", call.name, call.arguments)
    res = await nxt(call)
    print("done:", call.name, res.ok)
    return res

dispose = rt.plugins.hook("tools/execute", audit_tool, priority=50)
# Later:
dispose()
```
Supported waterfalls: `agent/pre-step`, `tools/execute`.

### 7. Lazy `SKILL.md` Loader, MCP Tools & Background Jobs
```python
from harness.core import SkillRegistry
from harness.tools.mcp import mount_mcp_tools

# Lazy skills (zero prompt tokens until activated)
skills = SkillRegistry(["./skills"])
print(skills.list())
await skills.activate_and_emit("deploy-guide", event_bus=rt.event_bus, run_id="r1", agent_id="dev", session_id="s1")

# Background jobs
job = await rt.jobs.start("index", lambda: my_async_task())
done = await rt.jobs.wait(job.id, timeout=30.0)

# MCP tool mounting (returns bulk disposer)
# unmount = await mount_mcp_tools(tool_registry, mcp_client, prefix="mcp_")
```

### 8. Interactive TUI CLI *(Discontinued - Cut off at v0.4.0)*
> **Discontinued:** The TUI (`--tui` and `tui/`) is discontinued and cut off at `v0.4.0` (last updated version). Use `zeroharness web` instead.

```powershell
$env:PYTHONPATH="src"
python -m harness.cli --tui --model nvidia:qwen/qwen4-35b-a3b --storage ./data --coding-tools
```
Slash commands inside `--tui`: `/permission <mode>`, `/sessions`, `/consolidate`, `/exit`.

### 9. Complete Event Stream Reference

| Event Type | Durable | Purpose |
|---|---|---|
| `run.start` / `run.end` | Yes | Run lifecycle, final output, token usage |
| `step.start` / `step.end` | Yes | Step lifecycle and per-step usage |
| `thinking.delta` / `token.delta` | No | Incremental live reasoning & output deltas |
| `tool.call` / `tool.result` | Yes | Tool arguments, status, preview, `spill_ref` |
| `context.injection` | Yes | `time-context`, `agent-instructions`, `repeat-tool-reminder`, `skill`, `mirage` |
| `todo.updated` | Yes | Live checklist state |
| `permission.mode` | Yes | Per-session mode transitions (`read-only` / `workspace-write` / `full-access`) |
| `memory.recalled` / `memory.consolidated` | No / Yes | L4 recall stats and consolidation reports |
| `swarm.task_started` / `swarm.task_completed` | No | Logical Swarm DAG lifecycle |
| `job.updated` | No | Background job transitions |
| `error` | Yes | Structured failure details |
