# Micro Harness v0.3.0 Release Notes

**Release Date:** 2026-12-26  
**Publisher:** TrixSec  
**Package:** `microharness==0.3.0` (Zero Python runtime dependencies) · `@micro-harness/tui@0.3.0` (Zero `node_modules`)

## Summary of Changes Since v0.2.0-dev

`v0.3.0` spans **67 changed tracked files (+4,569 / -978 lines)** and **13 new modules**, focused on eliminating hallucination, unlocking long-horizon reliability, and upgrading the terminal experience.

### 1. Grounded, Non-Hallucinating Memory & Runtime Discipline
- **Typed `MEMORY.md` (`memory_read` / `memory_write` / `memory_search`)**: Dual-scope (`global` + `workspace`) Markdown memory restricted to four non-task categories (`user`, `feedback`, `project`, `reference`) with automatic staleness tagging and bounded truncation.
- **Removed speculative profiling**: Deleted `UserAdaptationEngine` (`adaptation.py`) and `user_profile.json` so the model never invents unstated preferences.
- **Reasoning & context continuity**: Preserves `reasoning_content` across multi-step tool turns, adds post-compaction `[Compact File References]` recovery, and adds `FileHistory` snapshots, `Hooks`, `SettingsManager`, and `cost.py` accounting.

### 2. Deferred Tool Discovery, Headless Browser & Blocking `ask_user`
- **Deferred `tool_search`**: Keeps Turn 1 context lean while making 18+ tools (`web_fetch`, `web_search`, `browser`, `lsp_*`, `task_*`, `team_*`, `send_message`, `monitor`, `config_manage`, `exit_worktree`, `enter_worktree`, `apply_patch`, `notebook_edit`, `schedule_wakeup`, MCP resources, `brief_user`) loadable on demand.
- **Zero-dependency CDP browser (`browser.py`)**: Headless Chrome/Edge automation with `@e1` snapshot refs, `click`, `fill`, `screenshot`, and JS evaluation.
- **Blocking `ask_user` (`interaction.py`)**: Real human-in-the-loop question cards with options, custom text, and skip support.

### 3. Long-Horizon Limits & Transport Upgrades
- Removed hidden throttles: `Budget(max_steps=500)`, `read_file` up to 2,000 lines, `100 KB` spill threshold, `120s` shell timeout (`605s` max), `600s` HTTP stream timeout, `32,000` default Anthropic `max_tokens`, and 3-breakpoint ephemeral prompt caching.
- Added background shell `<task-notification>` completion callbacks, declined-call hard-stop handling, MSYS `/c/...` Windows path normalization, and per-model reasoning effort tiers (`off`, `low`, `medium`, `high`, `xhigh`, `max`).

### 4. Upgraded Zero-Dependency TypeScript TUI & Idle Recaps
- Chronological `Thought #N` + `●`/`⎿` tool tree with colored diffs, animated spinner + `✻ Baked for Xs · done H:MM AM`, `! <cmd>` direct shell escape, `Ctrl+O` verbose toggle, `Shift+Tab` mode cycle, `Esc` interrupt / double-`Esc` rewind (`/undo`, `/revert`), interactive arrow-key question selector, queued prompt chips, and aligned Markdown tables.
- Added idle session recaps (`※ recap:`) and `/recap` command.

## Verification
- **Python test suite:** `102 passed, 0 failed` (`pytest tests -q`)
- **TUI test suite:** `5 passed, 0 failed` (`@micro-harness/tui@0.3.0`)
- **Zero Python runtime dependencies:** `dependencies = []` in `pyproject.toml`
