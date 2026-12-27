# `harness/tools` Directory Layout

Each built-in tool family lives in its own focused package directory while top-level facades (`fs.py`, `shell.py`, `deferred_tools.py`, `extra_tools.py`, `interaction.py`, etc.) preserve backwards-compatible imports and stable KV-cache tool registration order.

## Core Tool Infrastructure

| File | Responsibility |
|---|---|
| `base.py` | `ToolSpec` dataclass, `@tool` decorator, and JSON-schema derivation |
| `registry.py` | `ToolRegistry` (cache-stable append-only ordering, deferred schema loading) and `partition_tool_calls` |
| `spill.py` | `SpillStore` for persisting large tool outputs outside context |
| `shared/` | Shared `FileReadTracker`, fuzzy-edit/syntax helpers (`fs_helpers.py`), and task/team state mirrors (`state.py`) |

## Per-Tool Packages

| Directory | Exposed Tool(s) |
|---|---|
| `AgentTool/` | Subagent delegation (`SubagentDelegator`) & built-in presets (`Explore`, `Plan`, `Verification`, `fork`) |
| `AskUserQuestionTool/` | `ask_user` (structured 1–4 question interactive cards over SSE) |
| `BashTool/` | `run_shell`, `read_shell_output`, `stop_shell`, command exit-code semantics |
| `BriefTool/` | `brief_user` (user-facing briefs with validated attachments and `ui.brief` events) |
| `BrowserTool/` | Headless CDP browser control tools |
| `CodeModeTool/` | `code_mode` sandboxed Python batch execution |
| `ConfigTool/` | `config_manage` + `supported_settings.py` whitelist |
| `CronTool/` | `automation`, `cron_create`, `cron_list`, `cron_delete` (`AutomationManager`) |
| `FileEditTool/` | `edit_file`, `multi_edit`, `apply_patch` |
| `FileReadTool/` | `read_file`, `read_files`, `code_outline` |
| `FileWriteTool/` | `write_file` |
| `GenUITool/` | Flow-graph validation and ASCII/UI rendering helpers |
| `GlobTool/` | `glob_files` (newest-first mtime sorted) |
| `GrepTool/` | `grep_text` (`content`, `files_with_matches`, `count`, `multiline`, `file_type`, pagination) |
| `LSPTool/` | Language Server Protocol diagnostics/navigation tools |
| `MCPTool/` | `connect_mcp_servers`, `mount_mcp_tools`, `list_mcp_resources`, `read_mcp_resource` |
| `MemoryTool/` | Scoped persistent file memory (`MEMORY.md` index + topic files) |
| `MonitorTool/` | `monitor` non-blocking shell condition watch loops |
| `NotebookEditTool/` | `notebook_edit` (`.ipynb` cell replace, insert, delete by `cell_id` or `cell_index`) |
| `PlanModeTool/` | `enter_plan_mode`, `exit_plan_mode` |
| `REPLTool/` | `repl_eval`, `repl_reset` (persistent per-session Python REPL) |
| `SendMessageTool/` | `send_message` (teammate messages, `*` broadcast, subagent steering, `shutdown_request`) |
| `SendUserFileTool/` | `send_user_file` (verified workspace file delivery over `ui.file`) |
| `SleepTool/` | `schedule_wakeup` (non-blocking background wakeup), `sleep_wait` |
| `SnipTool/` | `snip_context` (prune older turns while preserving recent tail) |
| `TaskTools/` | `task_create`, `task_get`, `task_list`, `task_update`, `task_output`, `task_stop` |
| `TeamTools/` | `team_create`, `team_delete` |
| `TodoTool/` | Session todo tracking (`TodoStore`, `make_todo_tools`) |
| `ToolSearchTool/` | `tool_search` (`select:`, `+required`, keyword ranking for deferred tools) |
| `VerifyPlanExecutionTool/` | `verify_plan_execution` (plan-vs-diff and test-command verifier) |
| `WebTools/` | `web_fetch`, `web_search` |
| `WorkflowTool/` | `run_workflow` (declarative parallel-wave DAG workflow runner) |
| `WorktreeTool/` | `create_worktree`, `exit_worktree` |
