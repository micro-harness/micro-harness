# Changelog

All notable changes to **ZeroHarness** (`zeroharness`) by **TrixSec** are documented in this file.

## [0.4.20] - 2027-01-02

### Added
- **Windows Desktop App & Installer (`desktop/`, `ZeroHarnessSetup.exe`)**:
  - Native frameless WebView2 desktop wrapper (`ZeroHarness.exe`) with bundled `zeroharness-server` runtime (zero Python setup required), integrated window controls, silent in-place auto-updater (`/S`), and NSIS single-file installer.
- **Multi-Account Connector Slash Commands (`extensibility/commands.py`, `builtin_skills/connector/SKILL.md`, `PluginsPage.tsx`)**:
  - Added `/<connector> add-account [label]`, `use-account`, and `accounts` support, plus prefilling `/<connector> add-account ` from the Plugins UI.

### Changed
- **Web UI Polish (`web-app/src/`)**:
  - Focused `760px` centered chat spine, matte charcoal palette with WCAG AA+ contrast, `16px` assistant typography, icon-only hover actions, single-row borderless composer controls, inline full-page views for Providers/Plugins/Settings, frosted toast notifications, and isolated Browser panel scroll.
  - Restored pending `ask_user` / `ask_secret` questions across page refresh and increased question timeout to `1800s`.

## [0.4.19] - 2027-01-01

### Added
- **Claude Code Subagent Parity Upgrades (`swarm/delegation.py`, `swarm/presets.py`)**:
  - `scope_path` subdirectory scoping on `spawn_subagent` (wraps `glob_files`/`grep_text` to default `path` to `scope_path`).
  - Parallel multi-ID `wait_for_subagent(task_id="", task_ids=[...], timeout_seconds=120.0)` via `asyncio.gather`.
  - Resumable subagents via `resume_subagent(task_id, prompt)` reusing the existing `sess_sub_<id>` session and prompt cache.
  - Fast-model routing for `Explore` subagents (`fast_model` parameter / `ZEROHARNESS_EXPLORE_MODEL` env var).
  - Throttled `subagent.progress` heartbeats (`>= 1.5s`) reporting `tool_count`, `last_tool`, `usage`, and `elapsed_ms`.
- **Plan Mode & Plan Approval Dock (`tools/PlanModeTool/tool.py`, `extensibility/commands.py`, `web-app/src/App.tsx`)**:
  - Added `/plan` slash command, `EnterPlanMode`/`ExitPlanMode` tools, and Plan Approval Dock in the Web UI.
- **Hot-Reloadable Extensions & Smart `/watch` Audio Check (`extensibility/extensions.py`, `builtin_skills/watch/`)**:
  - Added `extensions.reload()` so newly created skills and connectors work immediately in the same session.
  - Updated `/watch` to skip transcription engine questions when a video has no audio stream.

### Fixed
- **Subagent & Budget Reliability (`core/types.py`, `core/runtime.py`, `context/prompts.py`, `swarm/delegation.py`)**:
  - Increased default `Budget.max_tokens` to `2_000_000`, skipped MCP server startup inside child subagents, prevented `Explore`/`Plan`/`Verification` presets from forking parent context, fixed `delegator._handles` in `interrupt_subagent`, and added batching/verification rules to `DEFAULT_SYSTEM_PROMPT`.

## [0.4.16] - 2026-12-31

### Fixed
- **Backend TTFT & Decode TPS (`react.py`, `runtime.py`, `App.tsx`)**: Replaced frontend wall-clock TTFT/TPS estimates (which included tool execution and setup time) with per-step `time.perf_counter()` LLM prefill TTFT and decode-only `tok/s` metrics.
- **Session Model Persistence & Per-Session Drafts (`runtime.py`, `sessions.py`, `Composer.tsx`, `App.tsx`)**: Recorded active models in `run.start` and `GET /sessions/{id}/history` so resuming a session restores its model; scoped unsent composer text/images per session.
- **Revert Out-of-Range Fix & Live HTML Preview (`App.tsx`, `FileExplorerPanel.tsx`, `MessageItem.tsx`)**: Replayed `session.reverted` on session resume, handled unsaved trailing turns in revert/retry, and added sandboxed live HTML preview in File Explorer (Preview + Split) and `html` code blocks.
- **Streaming Provider Resilience (`transports.py`, `react.py`)**: Parsed `delta.reasoning` and SSE `"error"` payloads, surfaced explicit errors on empty/max-token responses, and auto-retried dropped `finish_reason=tool_calls` turns.
- **Unified `.zeroharness` Paths & Slash Command Highlighting (`paths.py`, `Composer.tsx`, `MessageItem.tsx`)**: Consolidated all storage, skill, rules, settings, and `.zeroharness_data` paths into `src/harness/core/paths.py` and highlighted `/commands` in the composer and chat bubbles.

## [0.4.15] - 2026-12-31

### Changed
- **Update-Aware TinyASR & Modularized Services (`services/tinyasr.py`, `perception/mirage.py`, `server.py`, `SettingsModal.tsx`)**:
  - Separated TinyASR status and GitHub release update checks (`check_tinyasr_update()`) into `src/harness/services/tinyasr.py`, keeping `src/harness/perception/mirage.py` focused strictly on Mirage (`cactus` + `pillow`).
  - Settings now shows the **Update** button for TinyASR only when a newer `tinyasr-v*` release is available, and clears/replaces the cached binary when updating.

## [0.4.14] - 2026-12-31

### Changed
- **Separate Mirage & TinyASR Installers in Settings (`server.py`, `api.ts`, `SettingsModal.tsx`)**:
  - Split `POST /mirage/install` (`cactus-compute` + `pillow`) and `POST /tinyasr/install` (`watch/scripts/setup.py --backend tinyasr`) into separate endpoints and Settings rows.
  - Hid the **Install Mirage** button when Mirage is already installed and removed the dependency checklist from Settings.

## [0.4.13] - 2026-12-30

### Added
- **Built-in `/watch` Video Understanding Skill (`builtin_skills/watch/`, `tools/tinyasr_cli/`)**:
  - Watch any video URL or local path using `yt-dlp` + `ffmpeg` contact sheets + captions or Whisper (`tinyasr`, `groq`, `openai`, `whisperx`, or `gemini` engine).
- **Direct Image & Native Video Input (`FileReadTool/tool.py`, `providers/base.py`, `catalog.py`, `transports.py`, `runtime.py`, `react.py`)**:
  - `read_file` forwards images directly to vision-capable models when Mirage is disabled, and forwards `.mp4`/`.webm`/`.mov`/`.mkv` clips (up to 25MB) as `video_url` / `input_video` to native-video models (`nemotron-3.5-super`, `gemini-2.5`, `gemini-3`).
- **Secure Credential Prompt `ask_secret` (`AskUserQuestionTool/tool.py`, `QuestionCard.tsx`, `server.py`)**:
  - Prompts for API keys/secrets in a masked dock input and writes them directly to `.env`, JSON, or raw files on the backend without exposing secret values in chat history, SQLite, or LLM context.
- **One-Click Mirage & Fallbacks Installer (`mirage.py`, `server.py`, `SettingsModal.tsx`)**:
  - Added fallback status checks (`cactus-compute`, `pillow`, `ffmpeg`, `yt-dlp`, `tinyasr`) and `POST /mirage/install` in Settings.

### Fixed
- **Automatic Mirage Fallback on Vision Errors (`react.py`)**:
  - On multimodal errors (such as NVIDIA NIM `503` content-safety screening), `react.py` converts `Message.images` via Mirage `offload_oldest_images` and retries instead of terminating the agent loop.
- **Session Persistence, Live Reconnect & Event Order (`runtime.py`, `server.py`, `sessions.py`, `static.py`, `App.tsx`, `QuestionCard.tsx`)**:
  - Detach-on-close SSE streaming keeps agents running across browser refreshes and reconnects live via `GET /events`.
  - Emitted `run.start` before skill/Mirage `context.injection` so injections stay below the user prompt, showed new sessions in Recents immediately, enabled `force=true` steering, docked `QuestionCard` with `Minimize`/hidden composer so chat stays scrollable, and prioritized `web-app/dist/` over stale `web_dist/` in local checkouts.
  - Lowered `OpenAICompatTransport` default timeout to `90s` with `30s` stale-socket recovery on pooled connections, and removed unused `SOUL.md`.

## [0.4.12] - 2026-12-29

### Added
- **Plugin Marketplaces & `/plugin:skill` Slash Invocation (`extensions.py`, `skills.py`, `commands.py`, `runtime.py`, `server.py`, `Composer.tsx`, `App.tsx`)**:
  - Added `/plugin marketplace add|list|remove|update` and `<plugin>@<marketplace>` resolution in `install_plugin()`.
  - Added `plugin:skill` namespacing in `SkillRegistry`, direct `/plugin:skill` expansion in `Runtime.run()`, dynamic skill entries in `GET /commands`, and Web UI `/` autocomplete.
- **Black-Z Brand Icon Assets (`assets/zeroharness-mark.*`, `HeaderBar.tsx`, `README.md`)**:
  - Updated the ZeroHarness Z monogram to black on a light squircle across SVGs, 512x512 PNG/JPG assets, README, and Web UI header.

### Fixed
- **Immediate Stop Cancellation for Running Tools (`BashTool/tool.py`, `react.py`, `runtime.py`, `sessions.py`, `App.tsx`)**:
  - Switched `run_shell` to `asyncio.create_subprocess_exec` so Stop / Force Steer immediately kills active shell subprocesses instead of waiting for command timeouts.
  - Cancelled `pre_exec_tasks` on `ctx.cancelled`, added bounded `1.5s` cancel waits on sequential tool batches, and added `POST /sessions/{sid}/cancel` wired to the Web UI Stop button.
- **Prompt Action Bias & Relative Path Permissions (`prompts.py`, `permissions.py`, `delegation.py`)**:
  - Updated `DEFAULT_SYSTEM_PROMPT` to inspect local facts directly with read-only/reversible tools without asking first and apply `feedback` preferences silently.
  - Fixed `PermissionPolicy.is_within_writable_root()` to resolve relative paths against `workspace_root` instead of `os.getcwd()`.
  - Updated `spawn_subagent` guidance so the parent does not redundantly call `wait_for_subagent` after automatic completion delivery.

## [0.4.11] - 2026-12-28

### Added
- **Elevated Hairline Feed (`WorkingBlock.tsx`, `App.tsx`, `tokens.css`)**:
  - Replaced fragmented step bubbles with a single 1px left hairline rail, grouped tool calls, separate chronological Thought rows, inline muted status notes, auto-folding for long-horizon runs, smooth spring accordions, and immediate pre-TTFT `Thinking...` feedback.
- **Mission Dock TODO (`MissionDock.tsx`, `TodoTool/tool.py`, `runtime.py`, `sessions.py`)**:
  - Floating task dock above the composer with live progress indicator, expandable Mission Plan sheet, persistent dismiss (`DELETE /sessions/{sid}/todos`), and SQLite hydration so `todo_read()` and the Web UI stay synced across restarts.
- **Subagent Portal Dive (`SubagentPortal.tsx`, `delegation.py`, `server.py`, `api.ts`)**:
  - Inline subagent pills that dive into a full-canvas subagent view hydrated from history and live SSE while the parent session continues running concurrently.
- **File Viewer & Image Lightbox (`files.py`, `FileExplorerPanel.tsx`, `Composer.tsx`, `MessageItem.tsx`)**:
  - Clickable file chips open files both inside and outside the workspace (read-only outside workspace), plus full-screen image lightbox previews before and after sending.

### Fixed
- **Long-Horizon History & Stability (`sessions.py`, `WorkingBlock.tsx`, `subproc.py`)**:
  - Fixed React hook ordering crash mid-stream in `WorkingBlock`, raised `/sessions/{sid}/history` replay limit to `10000` events with payload slimming, preserved `write_file` paths on large payloads, and eliminated Windows console popups across subprocess and tool calls via `CREATE_NO_WINDOW`.

## [0.4.10] - 2026-12-28

### Fixed
- **Visible Copy, Revert & Retry icon buttons (`MessageItem.tsx`, `tokens.css`)**:
  - Fixed `.msg-action-btn` opacity rule that hid Revert and Retry buttons on user messages even on hover, and added SVG Copy, Revert, and Retry icons to user messages plus a Copy icon on assistant replies.
- **Fast nested ripgrep search & tool ergonomics (`ripgrep.py`, `GlobTool/tool.py`, `GrepTool/tool.py`, `CodeModeTool/tool.py`, `BashTool/tool.py`, `prompts.py`)**:
  - Switched `VCS_EXCLUDES` to unanchored globs (`!.git`, `!node_modules`, `!.venv`, `!venv`, `!site-packages`, `!__pycache__`, `!.pytest_cache`) so `glob_files` and `grep_text` skip nested repo/dependency directories at every depth.
  - Capped `glob_files` and `grep_text` default result limits to `100`, prioritized `files_with_matches` for broad searches, deferred `run_python_batch` (`defer_loading=True`), and added an explicit POSIX Git Bash syntax note on Windows in `run_shell`.

## [0.4.9] - 2026-12-28

### Added
- **Force Steer & Cancel Steer (`runtime.py`, `sessions.py`, `react.py`, `Composer.tsx`, `App.tsx`)**:
  - `POST /sessions/{sid}/steer` now supports `force: bool` (`force=false` queues cleanly for the next step; `force=true` immediately cancels active thinking streams or running tool calls and redirects the agent with protocol-valid tool results).
  - Added `POST /sessions/{sid}/steer/cancel` (and `DELETE /sessions/{sid}/steer`) to cancel queued steers without disturbing the running turn.
  - Added a per-session inline **Queued steer** bar in the Web UI composer with **Force steer** and **Cancel** buttons.

## [0.4.8] - 2026-12-27

### Fixed
- **Per-session Web UI isolation (`App.tsx`, `Composer.tsx`)**:
  - Isolated streaming state, entries, thinking/tool steps, elapsed timer, abort controllers, pending questions, todos, and live metrics per `sessionId` so starting a new session or switching tabs while another session is running never leaks events or working status across sessions.
  - Background sessions keep streaming cleanly in memory and resume live seamlessly when switching back to their tab; Stop cancels only the active tab's run.
- **Eager web tools, ad filtering, and tool-search schemas (`WebTools/tool.py`, `ToolSearchTool/tool.py`, `prompts.py`, `MemoryTool/tool.py`)**:
  - Loaded `web_search` and `web_fetch` eagerly (`defer_loading=False`), filtered DuckDuckGo/Bing ad redirect URLs, and returned full JSON schemas from `tool_search`.
  - Restored `${MH_TOOL_GUIDANCE}` in `DEFAULT_SYSTEM_PROMPT`, removed refusal-priming phrasing at the top of the system prompt, and updated the memory recall guard to honor `feedback` and `user` preferences directly.

## [0.4.7] - 2026-12-27

### Fixed
- **Atomic topic-file memory & auto-writable memory directory (`MemoryTool/tool.py`, `runtime.py`, `prompts.py`, `context.py`)**:
  - `memory_write(name, description, memory_type, content, scope)` now atomically writes `<memory_dir>/<name>.md` with YAML frontmatter and upserts a single deduplicated index pointer in `MEMORY.md`.
  - `memory_read` supports reading individual topic slugs and `memory_search` searches both `MEMORY.md` and topic files.
  - Pre-creates `<storage>/memory/` and registers it as a writable root under `workspace-write` mode while surfacing its absolute path in runtime context.
  - Aligned `DEFAULT_SYSTEM_PROMPT` with the atomic memory contract and removed em-dash punctuation priming from system prompts and tool reminders.
- **Eliminated redundant read-back loops (`FileWriteTool/tool.py`, `FileEditTool/tool.py`, `MemoryTool/tool.py`)**:
  - Appended read-back suppression confirmation to `write_file`, `edit_file`, `multi_edit`, `apply_patch`, and `memory_write` results.
- **Stable multi-step prefix caching & durable thinking traces (`react.py`, `App.tsx`)**:
  - Pinned loaded workspace `agent_instructions` across all steps of a run so prefix caching stays stable.
  - Persisted durable `thinking.complete` events in SQLite and replayed thinking blocks on Web UI session load.
- **Instant PyPI update detection (`update.py`)**:
  - Switched update checks to the PEP 691 PyPI Simple API (`application/vnd.pypi.simple.v1+json`) with `/json` fallback, 60s cache TTL, and stale-CDN rejection when `latest < current`.

## [0.4.6] - 2026-12-27

### Fixed
- **Persistent global provider credentials & storage (`streaming/server.py`, `server.py`, `oauth.py`, `session_memory.py`, `tui.py`)**:
  - `POST /settings` now writes API keys to `<storage>/.env` (`~/.zeroharness/.env` by default) instead of keeping them only in process RAM.
  - `_resolve_env_path()` always persists UI-configured keys to `<storage>/.env` and `_serve()` loads `<storage>/.env` on boot so keys, OAuth tokens, sessions, and settings survive upgrades and directory switches.
  - Unified all fallback storage paths (`OAuthProviderManager`, `CustomProviderStore`, `session_memory`, and `tui.py`) to `~/.zeroharness`.

## [0.4.5] - 2026-12-27

### Fixed
- **Reliable one-click auto-restart on Windows/macOS/Linux (`update.py`, `streaming/server.py`, `server.py`, `App.tsx`)**:
  - Prevented `SSEServer.stop()` and `_graceful_restart()` from deadlocking on `wait_closed()` while `/events` SSE connections are open.
  - Redirected detached replacement process stdio cleanly to `<storage>/restart.log` + `DEVNULL` so Windows `DETACHED_PROCESS` never crashes on invalid console handles.
  - Added `--restarting` port-wait (`8s`) so the upgraded server rebinds the exact same port instead of drifting to the next port, and explicitly closed `EventSource` in the browser before polling `/health`.

## [0.4.4] - 2026-12-27

### Fixed
- **Grounded away recaps (`recap.py`, `sessions.py`, `App.tsx`, `MessageItem.tsx`)**:
  - Added strict anti-hallucination system grounding (`temperature=0.0`), explicit greeting fallback (`No task is underway yet. Tell me what you'd like help with next.`), skipped unanswered/errored turns, stripped echoed `※ recap:` prefixes, and preserved compact `[tools: ...]` digests plus persisted `session_memory/<sid>.md` context.
  - Matched 5-minute blur/away trigger with automatic abort on refocus and `hasSummarySinceLastUserTurn` deduplication.
  - Rendered recaps as a dedicated dimmed italic `※ recap:` strip with clickable `(turn off recaps in /config)` link, persisted `recaps_enabled` toggle in Settings, and `/config` + `/recap` slash command handlers.

## [0.4.3] - 2026-12-27

### Added
- **In-app update indicator & one-click auto-restart (`GET /update/status`, `POST /update/apply`, `HeaderBar.tsx`)**: Silently checks PyPI for newer `zeroharness` releases, displays a subtle `vX.Y.Z · Update` pill in the Web UI header, runs `pip install --upgrade zeroharness`, cleanly releases the socket and respawns the backend (`--no-open`), and automatically reloads the Web UI once the upgraded server is online.
- **Health version field**: `GET /health` now returns the active runtime `version`.

### Changed
- Updated header inline brand icon to the ZeroHarness **Z** monogram.
- Cleaned up marketing phrasing across `README.md`, `CHANGELOG.md`, `pyproject.toml`, and `docs/cookbook.md` to focus strictly on harness architecture and runtime capabilities.

## [0.4.2] - 2026-12-27

### Added
- **Global persistent storage (`~/.zeroharness/`)**: Default `--storage` and `.env` credential resolution now persist provider credentials, settings, and sessions globally across any working directory.
- **Smart default model auto-selection**: Automatically picks a ready model from any configured provider on startup.
- **First-run Web UI onboarding CTA**: Displays a `"Connect a provider to start ->"` action on the empty Welcome screen when no providers are configured yet.

### Fixed
- **Actionable missing-key errors**: Cloud transports now fail immediately before hitting the network with a clear prompt to open **Providers** instead of returning a raw `HTTP Error 401: Unauthorized`.

## [0.4.1] - 2026-12-27

### Fixed
- Updated `README.md` with absolute `raw.githubusercontent.com` ZeroHarness SVG logo URL and orange `for-the-badge` PyPI monthly downloads badge so both GitHub and PyPI render the brand banner cleanly.

## [0.4.0] - 2026-12-27

### Added
- **Rebrand to ZeroHarness (`zeroharness`)**: Renamed package, CLI entrypoints (`zeroharness`, `zeroharness-web`, `zeroharness-server`, `zeroharness-tui`), GitHub links (`zeroharness-ai/zeroharness`), Web UI title/wordmarks, and SVG brand assets (`assets/logo.svg`, `assets/logo-mark.svg`).
- **One-Command Web UI Launcher (`zeroharness web` / `zeroharness-web`)**: Serves the pre-built React Web UI directly from `SSEServer` on a single port (`src/harness/streaming/routes/static.py`), auto-picks the next free port if busy, and opens the browser automatically (zero Node.js required for PyPI installs; `--dev` mode spawns Vite HMR alongside the backend).
- **Bundled React Web UI (`web-app/`)**:
  - Code-split OLED dark UI with frosted composer and monochrome **Working** status pill.
  - **Unified Providers Modal (`ProvidersPage.tsx`)**: Configure provider accounts, `.env` keys, and custom OpenAI-compatible endpoints with live model and reasoning-level discovery.
  - **Real-Time WebSocket Live Browser (`GET /browser/ws`, `GET /browser/stream`, `BrowserPanel.tsx`)**: Hardware-composited CDP `Page.startScreencast` over a full-duplex `TCP_NODELAY` WebSocket into a latest-frame-only `ImageBitmap` canvas with click/drag/hover/wheel, `Ctrl+V`/`Ctrl+A`/`Ctrl+C`/`Ctrl+Z` forwarding, resize sync, and one-click **Send to chat** screenshot attachment.
  - **Workspace File Explorer, Markdown/Code Viewer & Live Editor (`GET /files/tree`, `GET /files/read`, `POST /files/write`, `POST /files/create`, `FileExplorerPanel.tsx`)**: Lazy folder tree, recursive filename search, YAML frontmatter + GFM + KaTeX + interactive Mermaid SVG Markdown renderer, zero-dep syntax highlighting with line numbers and in-file find (`Ctrl+F`), live syntax-highlighted editor + Markdown split preview (`Ctrl+S` save), and automatic `file.changed` SSE sync when the agent modifies open files.
  - **Sidebar Quick-Nav & Session Management**: Pinned, Recents (8 + expandable overflow), Archived, and live Subagents sections with outside-sidebar row-tracking context menu (Pin, Rename, Copy transcript, Copy ID, Fork, Open in new tab, Archive, Delete) plus native OS File Explorer workspace picker (`POST /workspace/pick`).
  - **Code-Splitting**: Lazy-loaded `IntelligentUiView`, `ProvidersPage`, `FileExplorerPanel`, and `BrowserPanel` to keep initial Web UI load lean.
- **Model-Accurate Thinking Depths (`resolve_model_efforts`, `record_model_efforts`)**: Per-model effort levels resolved from live API metadata (Codex `supported_reasoning_levels`), bare model-name rules (never falsely matching vendor prefixes), and `catalog.json` `reasoning` flags across Backend, Web UI, and TUI.
- **Modular Server Architecture (`src/harness/streaming/routes/`)**: Split monolithic `server.py` into dedicated `files.py`, `browser.py`, `providers.py`, and `sessions.py` route modules.
- **Localhost Security Guard**: Strict `Origin` and `Host` loopback validation on `SSEServer` blocking cross-origin browser writes and DNS rebinding (`403 Forbidden`) with verified localhost-only CORS reflection.
- **TUI Parity (`tui/src/app.ts`, `tui/src/network/client.ts`)**: Added `/pin` and `/archive` commands and synced per-model `supported_efforts` + `default_effort` auto-clamping on model switches.
- **Modular Per-Tool Packages (`src/harness/tools/*/`)**: Reorganized all built-in tools into dedicated self-contained packages (`AgentTool`, `AskUserQuestionTool`, `BashTool`, `BrowserTool`, `FileReadTool`, `FileEditTool`, `FileWriteTool`, `GlobTool`, `GrepTool`, `CronTool`, `TaskTools`, `TeamTools`, `WebTools`, etc.) and added `/loop` interval scheduling.

### Deprecated
- **TypeScript TUI (`tui/`)**: Entering maintenance mode in `v0.4.0` and scheduled for discontinuation after the Web UI release in favor of `zeroharness web`.

### Changed
- Unified package versions across `pyproject.toml`, `src/harness/__init__.py`, `web-app/package.json`, and `tui/package.json` to `0.4.0`.
- Un-ignored `web-app/` in `.gitignore` (keeping `web-app/node_modules/` and `web-app/dist/` ignored).
- Suppressed `@openuidev/react-lang` auto-mounted dev inspector badge cleanly in `web-app/index.html` and `tokens.css`.
- Removed dead `/adaptation` frontend requests and leftover external comments.

## [0.3.1] - 2026-12-26

### Added
- **SVG brand assets**: Added `assets/logo.svg` and `assets/logo-mark.svg` and embedded the logo header in `README.md`.

### Fixed
- **TUI idle session recap (`tui/src/app.ts`)**: Re-armed the idle recap timer cleanly after each completed turn instead of only on `run.start`, ignored stray mouse-move/release events (`?1003h`) so cursor movement doesn't reset the timer, and reduced default idle delay from 5 minutes to 90 seconds (configurable via `MICRO_HARNESS_RECAP_IDLE_MS`).

## [0.3.0] - 2026-12-26

*67 tracked files changed (+4,569 / -978 lines) plus 13 new runtime/test modules since `v0.2.0-dev`.*

### Added
- **Grounded, non-hallucinating `MEMORY.md` (`src/harness/tools/memory_tools.py`)**: Dual-scope (`global` + `workspace`) typed Markdown memory (`user`, `feedback`, `project`, `reference`) with staleness tagging, bounded truncation, and explicit `memory_read` / `memory_write` / `memory_search` tools.
- **Zero-dependency headless CDP browser (`src/harness/tools/browser.py`)**: Built-in Chrome/Edge DevTools Protocol driver supporting `navigate`, `@e1` accessibility snapshots, `click`, `fill`, `screenshot`, and JS evaluation.
- **Blocking `ask_user` interaction (`src/harness/tools/interaction.py`)**: Structured multiple-choice, custom-text, and skip question flow over SSE (`POST /questions/<id>/answer`).
- **Deferred tool discovery (`src/harness/tools/tool_search.py`, `deferred_tools.py`, `extra_tools.py`, `lsp.py`)**: 18+ extended tools (`web_fetch`, `web_search`, `browser`, `lsp_*`, `task_*`, `team_*`, `send_message`, `monitor`, `config_manage`, `exit_worktree`, `enter_worktree`, `apply_patch`, `notebook_edit`, `schedule_wakeup`, `list_mcp_resources`, `read_mcp_resource`, `brief_user`) kept deferred until loaded via `tool_search`.
- **Idle session recaps (`src/harness/core/recap.py`)**: Automatic or `/recap`-triggered concise session summaries (`Goal`, `Current task`, `Next action`) via `POST /sessions/<id>/recap`.
- **Core runtime subsystems**:
  - `src/harness/core/hooks.py` — Lifecycle hook registry (`PreToolUse`, `PostToolUse`, `Stop`, etc.).
  - `src/harness/core/settings.py` — Layered `.mh/settings.json` / user settings manager and `additionalDirectories` support.
  - `src/harness/core/file_history.py` — Per-turn file snapshot history for safe rewind.
  - `src/harness/core/commands.py` — Server-side slash command dispatcher (`/recap`, `/config`, `/branch`, `/compact`, etc.).
  - `src/harness/providers/cost.py` — Per-model token and USD cost accounting.
- **Per-model reasoning effort tiers**: Model-aware effort levels (`off`, `low`, `medium`, `high`, `xhigh`, `max`) in `transports.py` and the TUI.
- **Protocol & execution upgrades**:
  - Preserved `reasoning_content` across multi-step tool-use turns (`react.py` + `transports.py`).
  - Added 3-breakpoint ephemeral `cache_control` in `AnthropicMessagesTransport`.
  - Added post-compaction `[Compact File References]` recovery in `compaction.py`.
  - Added background shell `<task-notification>` completion callbacks (`shell.py` + `runtime.py`).
  - Added declined-call hard-stop handling and live subagent steering via `send_message`.
  - Added `skills.sh` search/install via `plugin_manage` and `/plugin install <github-url>` reporting exact skill and MCP/tool counts.
- **Upgraded zero-dependency TypeScript TUI (`tui/src/app.ts`, `client.ts`, `markdown.ts`, `renderer.ts`)**:
  - Chronological `Thought #N` + `●`/`⎿` tool tree with colored diffs.
  - Animated spinner + `✻ Baked for Xs · done H:MM AM` timing footer.
  - `! <cmd>` direct shell escape, `Ctrl+O` verbose toggle, `Shift+Tab` permission mode cycle, `Esc` interrupt / double-`Esc` rewind (`/undo`, `/revert`).
  - Interactive arrow-key question selector, `/recap`, `/config`, queued prompt chips, and aligned Markdown tables.
- **Test coverage**: Added `tests/test_grounded_memory_v030.py`, `tests/test_v030_runtime.py`, and `tests/test_fast_tools.py` (**102 Python tests** + **5 TUI tests** passing).

### Changed
- Default model updated to `nvidia:nvidia/nemotron-3.5-super-vl-120b-a12b`.
- Raised long-horizon runtime limits: `Budget(max_steps=500)`, `read_file` default `end_line=2000`, `spill_threshold_bytes=100_000`, `_head_tail(250, 250, max_chars=30_000)`, `run_shell` default timeout `120s` (max `605s`), HTTP stream timeout `600s`, Anthropic default `max_tokens=32000`, compaction summarizer `60,000` chars, and `recent_session_messages(limit=400)`.
- Normalized MSYS `/c/...` paths on Windows in `fs.py` and made `path` optional on `glob_files` / `grep_text`.
- Fixed `Runtime._resolve_provider` for live per-session model overrides.
- Standardized system prompt, codebase, and documentation branding to **Micro Harness** by **TrixSec**.

### Removed
- Removed `UserAdaptationEngine` (`src/harness/core/adaptation.py`, `tests/test_adaptation.py`, `user_profile.json`) to eliminate speculative user-preference hallucination.
- Removed the 4k `ContextCompactor` cap in `server.py` that prematurely truncated long-horizon runs.

## [0.2.0] - 2026-12-23

### Added
- **Batched & fast coding tools**: Added `read_files`, `multi_edit`, `code_outline`, and `run_python_batch` (`code_mode`) to cut round-trip tool latency on large codebases.
- **Context & compaction upgrades**: Added `repo_pulse` workspace overview and `microCompact` lightweight tool-result compaction.
- **CLI & budget controls**: Added `--max-steps`, `--max-tokens`, `--max-wall-seconds`, `--verbose`, `--trajectory` JSONL logging, and pre-completion wrap-up verification nudges.
- **TUI turn rewind**: Added `/undo` and `/revert` turn rewind commands and hid unknown `0k` context counters.
- **Benchmarking adapters**: Added Harbor / Terminal-Bench and SWE-bench adapters plus `BENCHMARK_REPORT_v0.1.0.md`.

### Fixed
- Guarded SSE reader thread in `transports.py` against closed event loops (`d8ab056`).
- Fixed `Runtime._resolve_provider` for live per-session model overrides (`172d5ef`).

## [0.1.0] - 2026-12-21

### Added
- **Zero-dependency Python agent runtime (`microharness`)**: Pure stdlib (`dependencies = []`, Python `3.11+`) kernel, CLI, and `asyncio` SSE/REST server.
- **Provider-agnostic multi-transport catalog**: Lazy `O(1)` catalog loader with OpenAI-compatible, native Anthropic, and native Google transports, live `{base_url}/models` discovery (5-minute cache), and strict dynamic context-window resolution.
- **SQLite session & memory store**: WAL + FTS5 full-text search, bounded BFS knowledge graph, temporal validity, JSONL export/import, and `revert_to_user_turn()` for message rewind and retry.
- **ReAct loop with mid-turn dynamism**: Per-step live model switching (`model.selection`), live tool registry refresh, mid-turn skill injection (`POST /sessions/{id}/inject-skill`), and `continue_run: true` resumption.
- **Non-blocking swarm delegation**: Fork/join subagents (`spawn_subagent`, `check_subagent`, `wait_for_subagent`) with automatic `<subagent_completion>` steering on `agent/pre-step`.
- **Open-ended hot-reload**: Live reload for `SOUL.md`, `personality.yaml`, `src/harness/**/*.py`, and `<storage>/hot_plugins/*.py` (`register_tool`, `register_route`, hooks, event bus).
- **Universal extensions & automations**: GitHub plugin/MCP installer (`plugin-manifest`, `codex`, `antigravity`, generic), optional `AutomationManager` (`enable_automations=False`), and optional `FlowGraph` generative UI (`enable_genui=False`).
- **Mirage image perception pipeline**: Content-addressed SHA-256 `image_id` SQLite cache with `AUTO` / `ON` vision routing.
- **Persistent server settings & security**: `<storage>/ui_settings.json`, live workspace switching (`GET/POST /workspace`, `GET /workspace/browse`), automatic session titles, 16 MB request body cap, optional `MICRO_HARNESS_API_TOKEN` bearer auth, and `is_relative_to()` path-traversal guards.
- **Zero-dependency TypeScript TUI (`tui/`)**: Node.js `22+` (`--experimental-strip-types`) interactive terminal UI with 24-bit theme palettes, multi-tab sessions, welcome screen, `/` command popup, collapsible `Thought`/`Tools`/`Context` blocks, `/models` & `/providers`, media explorer, and Settings toggles.
