---
name: connector
description: "Build, configure, and register SaaS or API connectors on demand (e.g. Linear, Notion, Slack, GitHub, Discord, Jira, Stripe, Dev.to, Vercel, Email) with guided setup, ask_secret credential capture, zero-dependency MCP server generation, and catalog registration."
allowed-tools: run_shell, read_file, write_file, edit_file, web_search, web_fetch, ask_user, ask_secret
---

# On-Demand Connector Builder

Build and connect only the integration the user asks for, using zero third-party Python dependencies.

## Strict Guardrails (No Hallucination, No Distraction)
1. **Use exact base directory:** `<skill_dir>` means the exact path printed after `Base directory for this skill:` at the top of this prompt.
2. **Never pass `~` to `read_file`, `write_file`, or `edit_file`:** Those file tools do NOT expand `~` and will create a literal `~` folder inside the workspace. Always resolve the absolute path first via `run_shell`:
   ```bash
   python -c "import pathlib; print((pathlib.Path.home() / '.zeroharness').as_posix())"
   ```
   Use that resolved absolute path (e.g. `<zh_dir>/connectors/<slug>/mcp_server.py`) for `read_file` and `write_file`. (`ask_secret` and `register_connector.py` expand `~` automatically.)
3. **Never guess API details:** Every base URL, auth header, endpoint path, and payload field in `mcp_server.py` must come from `<skill_dir>/references/examples.md` or an actual `web_search` / `web_fetch` result in this session.
4. **Stay focused (max 3 web calls):** Check `<skill_dir>/references/examples.md` FIRST. If the service is already there (Dev.to, GitHub, Vercel, Email), use it directly without web searches. Otherwise run at most 2-3 targeted `web_search` / `web_fetch` calls for official API/MCP docs (or `NangoHQ/nango` / `oomol-lab/open-connector` if auth headers are unclear—extract only HTTP/auth specs, never copy Node/TS code).
5. **Stop on skipped/failed secrets:** If `ask_secret` returns `User skipped` or `ERROR`, stop and ask the user whether to retry or cancel. Never use dummy tokens or register a broken connector.
6. **Zero external packages:** `mcp_server.py` must use Python stdlib only (`json`, `os`, `pathlib`, `sys`, `urllib.request`, `urllib.parse`, `urllib.error`, `imaplib`, `smtplib`). Do not run `pip install` or modify unrelated ZeroHarness files.

## Workflow

### 1. Resolve Paths & Check Existing State (Create vs Update)
Run one `run_shell` command to get `<zh_dir>` and check if `<slug>` is already in `connectors.json`:
```bash
python -c "import json, pathlib; zh=pathlib.Path.home()/'.zeroharness'; p=zh/'connectors.json'; print('ZH_DIR:', zh.as_posix()); print('EXISTING:', list(json.loads(p.read_text()).keys()) if p.is_file() else [])"
```
- **If `<slug>` already exists** and the user wants to **add missing tools/actions or fix an endpoint**:
  1. Read `<zh_dir>/connectors/<slug>/mcp_server.py` and `<zh_dir>/connectors/<slug>/spec.json` using `read_file` (resolved absolute paths).
  2. Add the new tool schema(s) to `TOOLS`, add their `dispatch()` handlers, and update `read_only_tools` / `write_delete_tools` in `spec.json`.
  3. Re-run `register_connector.py` (Step 5) and verify the new tool(s) live (Step 6). Do NOT re-ask for existing secrets unless auth scopes changed.
- **If `<slug>` already exists** and the user just wants to verify it works, run one safe read-only check and report.

### 2. Research All Available Methods & Let the User Choose
Read `<skill_dir>/references/examples.md` with `read_file`.
- If the service is in `examples.md`, follow that pattern directly (still ask the user if multiple options exist, like GitHub Remote MCP vs PAT).
- Otherwise, use `web_search` / `web_fetch` (2-4 targeted calls, using **short 3-5 word queries** like `"instagram mcp server github"` or `"linear api authentication"`) to discover **all possible ways** to connect this service so the user doesn't have to hustle:
  1. **Hosted / OAuth login MCP** (zero-setup browser sign-in, e.g. official remote MCP or open-source hosted MCP).
  2. **Official Remote HTTP/SSE MCP** with API key / bearer token.
  3. **API Key / Personal Access Token / App Password** with a local zero-dependency `stdio` `mcp_server.py`.
  4. **Session token / cookie / local browser fallback** (only if no official API/OAuth exists).
- **MANDATORY CHOICE BEFORE ACTION:** Before asking for any secret or writing `mcp_server.py`, call **`ask_user`** with the 2-4 viable methods you found (put the easiest / lowest-hustle option first with `(Recommended)`), explaining what each needs (e.g. "Sign in via browser OAuth" vs "Paste API key" vs "Paste session cookie"). Only build the method the user picks!

### 3. Guide User & Capture Secrets with `ask_secret`
1. Give the user short, exact steps to generate the token/key (exact URL/menu path + minimum required scopes).
2. Call `ask_secret` to save each secret directly into `~/.zeroharness/.env`:
   - `ask_secret(key_name="LINEAR_API_KEY", file_path="~/.zeroharness/.env", format="dotenv", header="Linear API Key", prompt="Paste your Linear Personal API Key from Settings -> Security & Access -> API.")`
   - Never ask the user to paste secrets in regular chat, and never echo secrets in `run_shell`.
   - If the user skips or `ask_secret` errors, stop here and ask how they want to proceed.

### 4. Write `mcp_server.py` and `spec.json` (All Core Actions)
For a local `stdio` connector, use `write_file` with the resolved `<zh_dir>` path:
- `<zh_dir>/connectors/<slug>/mcp_server.py`:
  - Copy `load_env_secret` and `run_stdio_loop` from `<skill_dir>/references/examples.md` (includes UTF-8 `reconfigure` for Windows, `User-Agent: ZeroHarness-MCP/1.0`, and `HTTPError` body reporting).
  - **Always include `page` + `per_page` on list/search tools** so large accounts (>100 items) can paginate completely, and **always use `args.get(...)` with clear `ValueError` messages** instead of `args["key"]` (which leaks raw `KeyError` strings).
  - **Create a tool for every core action** of the service on the first run (do not stop at 2 toy tools—cover read, list, search, get, create, update, delete, reply/send actions supported by the chosen auth method).
  - Give every tool a **rich, specific `description`** (including required IDs, pagination/format hints, and prerequisites like "Call `list_projects` first to get `project_id`") so `/<slug>` slash commands and `tool_search` work accurately without needing a separate `SKILL.md`.
  - Clearly separate `read_only_tools` (`list_*`, `get_*`, `search_*`) from `write_delete_tools` (`create_*`, `update_*`, `delete_*`, `send_*`, `reply_*`).
- `<zh_dir>/connectors/<slug>/spec.json`:
  ```json
  {
    "id": "<slug>",
    "name": "<Display Name>",
    "vendor": "By <Vendor>",
    "tagline": "<Short 1-line tagline>",
    "description": "<1-2 sentence description>",
    "url": "<Service base or docs URL>",
    "env_key": "<ENV_KEY_NAME>",
    "transport": "stdio",
    "command": "python",
    "args": ["~/.zeroharness/connectors/<slug>/mcp_server.py"],
    "try_prompts": ["<Example prompt 1>", "<Example prompt 2>"],
    "read_only_tools": [{"name": "list_items", "label": "List items", "desc": "List items"}],
    "write_delete_tools": [{"name": "create_item", "label": "Create item", "desc": "Create item"}]
  }
  ```
  (For remote HTTP/SSE MCPs, set `"transport": "http"`, `"url": "https://..."` and omit `"command"`/`"args"`.)

### 5. Register in ZeroHarness Catalog
Run `register_connector.py` via `run_shell` (it syntax-checks `mcp_server.py`, resolves `python` to the active interpreter, and updates `connectors.json` + `extensions.json`):
```bash
python "<skill_dir>/scripts/register_connector.py" --spec-json "<zh_dir>/connectors/<slug>/spec.json"
```
Confirm stdout prints `{"ok": true, ...}`. If it returns an error, fix `spec.json` or `mcp_server.py` and re-run.

### 6. Verify Live Before Reporting Done
For `stdio` servers, run a real JSON-RPC handshake + `tools/list` + one safe read-only `tools/call` via `run_shell`:
```bash
python -c "import json, pathlib, subprocess, sys; srv=pathlib.Path.home()/'.zeroharness'/'connectors'/'<slug>'/'mcp_server.py'; msgs=[{'jsonrpc':'2.0','id':1,'method':'initialize','params':{}},{'jsonrpc':'2.0','method':'notifications/initialized'},{'jsonrpc':'2.0','id':2,'method':'tools/list','params':{}}]; p=subprocess.run([sys.executable, str(srv)], input='\n'.join(json.dumps(m) for m in msgs)+'\n', text=True, capture_output=True, timeout=15); print(p.stdout); print('STDERR:', p.stderr)"
```
### 7. Multi-Account Support via Slash Commands
Users can add, list, or switch accounts on an existing connector using `/connector add-account <slug> [label]` or `/<slug> add-account [label]`, `/<slug> use-account <label>`, `/<slug> accounts`:
1. Read `<zh_dir>/connectors/<slug>/spec.json` and `mcp_server.py`.
2. Choose a normalized account slug (e.g., `work`, `personal`, `client2`; if none provided, ask with `ask_user` or default to `account2`).
3. Capture the new account's secret(s) via `ask_secret` using `<ENV_KEY>__<ACCOUNT_SLUG_UPPER>` (e.g., `DEVTO_API_KEY__WORK`) in `~/.zeroharness/.env`.
4. Update `spec.json` with `"accounts": {"default": "<ENV_KEY>", "<acct>": "<ENV_KEY>__<ACCT>"}` and `"active_account": "<acct>"` (or keep `"default"`), and update `mcp_server.py` so `load_env_secret()` resolves `args.get("account")` -> `spec["accounts"]` -> `spec["active_account"]` -> default `ENV_KEY`.
5. Add optional `"account": {"type": "string"}` to tool schemas (plus `list_accounts` / `switch_account` tools if helpful), re-run `register_connector.py`, and verify the new account live.
