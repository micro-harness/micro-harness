# microharness v0.1.0 - Developer Experimental Preview

Copyright (c) 2026 TrixSec - MIT License

> **Breaking Changes Notice:** `microharness v0.1.0` is a **developer experimental preview**. APIs, REST/SSE event formats, SQLite schema, tool interfaces, and CLI flags are unstable and may break in subsequent `0.x` releases without a deprecation window. Do not rely on `v0.1.0` for production workloads without pinning your version and validating upgrades.

## Release Scope

This release ships the two core surfaces:

1. **Python Agent Harness (`microharness`)**: Zero-dependency (`dependencies = []`, Python `3.11+`) runtime, CLI, and stdlib asyncio SSE/REST server.
2. **TypeScript TUI (`tui/`)**: Zero-`node_modules` interactive terminal client powered by Node.js `22+` (`--experimental-strip-types`).

## Highlights

- **225 built-in providers / 1,708 models** with lazy `O(1)` catalog loading, OpenAI-compatible + native Anthropic + native Google transports, live `{base_url}/models` discovery with 5-minute caching, and dynamic context window lookup (live provider metadata -> catalog match -> conservative minimum -> `0`/unknown; no hardcoded family guesses).
- **L0-L4 SQLite memory**: WAL + FTS5 full-text session search, bounded BFS knowledge graph, temporal validity, forgetting, JSONL export/import, and `revert_to_user_turn()` for message rewind & retry.
- **ReAct loop with mid-turn dynamism**: Per-step live model switching (`model.selection`), live tool registry refresh, mid-turn skill injection (`POST /sessions/{id}/inject-skill`), and `continue_run: true` resumption without duplicating user turns.
- **Non-blocking swarm delegation + automatic steering**: Fork/join child agents via `spawn_subagent`, `check_subagent`, and `wait_for_subagent`, with `<subagent_completion>` auto-steering on `agent/pre-step`.
- **Open-ended hot-reload**: Live reload for `SOUL.md`, `personality.yaml`, `src/harness/**/*.py`, and `<storage>/hot_plugins/*.py` (`register_tool`, `register_route`, hooks, event bus).
- **Universal extensions & automations**: GitHub plugin/MCP installer (`claude-code`, `codex`, `antigravity`, generic), optional `AutomationManager` (`enable_automations=False` default), and optional `FlowGraph` generative UI (`enable_genui=False` default).
- **Mirage image perception pipeline**: Content-addressed SHA-256 `image_id` SQLite cache with `AUTO` / `ON` routing.
- **Identity & self-learning**: `SOUL.md` + `personality.yaml` + swarm role overlays and `UserAdaptationEngine`.
- **Persistent server settings**: `<storage>/ui_settings.json` persists active model, toggles, and workspace root across restarts; live workspace switching via `GET/POST /workspace` and `GET /workspace/browse`.
- **Session naming**: Generated display titles persisted to `sessions.summary` while preserving raw `session_id` for developers.
- **Security hardening**: 16 MB request body cap, optional `MICRO_HARNESS_API_TOKEN` bearer auth (`hmac.compare_digest`), and `is_relative_to()` path-traversal guards in `extensions.py`.
- **TypeScript TUI**: 24-bit theme palettes, multi-tab sessions, centered welcome screen, anchored `/` command popup, independently collapsible `Thought`/`Tools`/`Context` blocks, `/models` & `/providers`, media explorer, and Settings toggles.

## Quick Start

### Python Harness Server

```bash
pip install -e .
python -m harness.server --host 127.0.0.1 --port 8765 --coding-tools
```

### Zero-Dependency TypeScript TUI

```bash
cd tui
node --experimental-strip-types src/index.ts --url http://127.0.0.1:8765
```

## Verification Baseline

- Python test suite: `pytest tests -q`
- TypeScript TUI SSE tests: `node --experimental-strip-types --test src/sse.test.ts`

## Known Limitations

- When an upstream provider's `/models` endpoint omits context window metadata and no catalog entry matches, `context_window` is reported as `0` (unknown) rather than guessing.
- Remote provider latency (TTFT) and rate limits depend on the upstream API provider.
- Breaking changes are expected across `0.1.x` / `0.2.x` while interfaces stabilize.
