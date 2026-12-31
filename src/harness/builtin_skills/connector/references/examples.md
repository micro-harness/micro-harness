# Connector Reference Examples

All local `stdio` MCP servers below use **Python stdlib only** (`json`, `os`, `pathlib`, `sys`, `urllib.request`, `imaplib`, `smtplib`) and read credentials directly from `os.environ` / `~/.zeroharness/.env` so secrets never enter LLM context.

Shared boilerplate for `~/.zeroharness/connectors/<slug>/mcp_server.py`:

```python
import json, os, pathlib, sys, urllib.error

def load_env_secret(key: str) -> str:
    val = os.environ.get(key, "").strip()
    if val:
        return val
    env_file = pathlib.Path.home() / ".zeroharness" / ".env"
    if env_file.is_file():
        for line in env_file.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if line.startswith("export "):
                line = line[7:].strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                if k.strip() == key:
                    return v.strip().strip('"').strip("'")
    return ""

def run_stdio_loop(tools: list[dict], dispatch):
    if hasattr(sys.stdin, "reconfigure"):
        sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    for raw in sys.stdin:
        raw = raw.strip()
        if not raw:
            continue
        try:
            msg = json.loads(raw)
        except json.JSONDecodeError:
            continue
        mid = msg.get("id")
        method = msg.get("method", "")
        if method == "initialize":
            res = {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "zeroharness-connector", "version": "0.1.0"},
            }
        elif method.startswith("notifications/"):
            continue
        elif method == "ping":
            res = {}
        elif method == "tools/list":
            res = {"tools": tools}
        elif method == "tools/call":
            params = msg.get("params") or {}
            try:
                out = dispatch(params.get("name", ""), params.get("arguments") or {})
                res = {"content": [{"type": "text", "text": json.dumps(out, indent=2) if not isinstance(out, str) else out}]}
            except urllib.error.HTTPError as exc:
                body = exc.read().decode("utf-8", errors="replace")[:500]
                res = {"isError": True, "content": [{"type": "text", "text": f"HTTP {exc.code}: {body}"}]}
            except Exception as exc:
                res = {"isError": True, "content": [{"type": "text", "text": str(exc)}]}
        else:
            res = {}
        if mid is not None:
            sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": mid, "result": res}) + "\n")
            sys.stdout.flush()
```

---

## 1. Dev.to (`devto`) - API Key `stdio` MCP

- **Setup instructions for user:** `https://dev.to/settings/extensions` -> **DEV Community API Keys** -> Generate API Key.
- **Capture secret:** `ask_secret(key_name="DEVTO_API_KEY", file_path="~/.zeroharness/.env", format="dotenv", header="Dev.to API Key")`
- **Server (`~/.zeroharness/connectors/devto/mcp_server.py`):**

```python
import json, urllib.request

API_KEY = load_env_secret("DEVTO_API_KEY")

def _req(path: str, method: str = "GET", payload: dict | None = None):
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(
        f"https://dev.to/api{path}",
        data=data,
        method=method,
        headers={"api-key": API_KEY, "Content-Type": "application/json", "User-Agent": "ZeroHarness/1.0"},
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))

TOOLS = [
    {"name": "list_my_articles", "description": "List your published and unpublished Dev.to articles.", "inputSchema": {"type": "object", "properties": {"per_page": {"type": "integer", "default": 10}}}},
    {"name": "get_article", "description": "Get full Dev.to article by numeric ID.", "inputSchema": {"type": "object", "properties": {"id": {"type": "integer"}}, "required": ["id"]}},
    {"name": "create_article_draft", "description": "Create an unpublished Dev.to article draft.", "inputSchema": {"type": "object", "properties": {"title": {"type": "string"}, "body_markdown": {"type": "string"}, "tags": {"type": "array", "items": {"type": "string"}}}, "required": ["title", "body_markdown"]}},
]

def dispatch(name: str, args: dict):
    if name == "list_my_articles":
        return _req(f"/articles/me/all?per_page={int(args.get('per_page', 10))}")
    if name == "get_article":
        return _req(f"/articles/{int(args['id'])}")
    if name == "create_article_draft":
        return _req("/articles", method="POST", payload={"article": {"title": args["title"], "body_markdown": args["body_markdown"], "published": False, "tags": args.get("tags", [])}})
    raise ValueError(f"Unknown tool: {name}")

if __name__ == "__main__":
    run_stdio_loop(TOOLS, dispatch)
```

- **Catalog `spec.json`:**
```json
{
  "id": "devto",
  "name": "Dev.to",
  "vendor": "By Forem / Dev.to",
  "tagline": "Read, draft, and manage Dev.to articles",
  "description": "Connect Dev.to to list your articles, read posts, and create markdown drafts.",
  "url": "https://dev.to",
  "env_key": "DEVTO_API_KEY",
  "transport": "stdio",
  "command": "python",
  "args": ["~/.zeroharness/connectors/devto/mcp_server.py"],
  "try_prompts": ["List my recent Dev.to drafts", "Create a Dev.to draft from our latest release notes"],
  "read_only_tools": [
    {"name": "list_my_articles", "label": "List my articles", "desc": "List your Dev.to published and draft articles"},
    {"name": "get_article", "label": "Get article", "desc": "Fetch a Dev.to article by ID"}
  ],
  "write_delete_tools": [
    {"name": "create_article_draft", "label": "Create article draft", "desc": "Create an unpublished draft on Dev.to"}
  ]
}
```

---

## 2. GitHub (`github`) - Official Remote MCP or PAT `stdio` MCP

### Option A: Official Remote MCP
- **Setup:** `github.com/settings/tokens` -> Fine-grained or Classic PAT.
- **Capture secret:** `ask_secret(key_name="GITHUB_PERSONAL_ACCESS_TOKEN", file_path="~/.zeroharness/.env", format="dotenv", header="GitHub PAT")`
- **Catalog `spec.json`:**
```json
{
  "id": "github",
  "name": "GitHub",
  "vendor": "By GitHub",
  "tagline": "Inspect repos, issues, pull requests, and workflows",
  "url": "https://api.githubcopilot.com/mcp/",
  "env_key": "GITHUB_PERSONAL_ACCESS_TOKEN",
  "transport": "http",
  "try_prompts": ["List my open pull requests", "Summarize recent issues in this repo"]
}
```

### Option B: Local `stdio` MCP (`~/.zeroharness/connectors/github/mcp_server.py`)
```python
import json, urllib.request

TOKEN = load_env_secret("GITHUB_PERSONAL_ACCESS_TOKEN")

def _gh(path: str, method: str = "GET", payload: dict | None = None):
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(
        f"https://api.github.com{path}",
        data=data,
        method=method,
        headers={"Authorization": f"Bearer {TOKEN}", "Accept": "application/vnd.github+json", "User-Agent": "ZeroHarness/1.0"},
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))

TOOLS = [
    {"name": "list_repos", "description": "List authenticated user's repositories.", "inputSchema": {"type": "object", "properties": {"per_page": {"type": "integer", "default": 15}}}},
    {"name": "list_issues", "description": "List issues for owner/repo.", "inputSchema": {"type": "object", "properties": {"owner": {"type": "string"}, "repo": {"type": "string"}}, "required": ["owner", "repo"]}},
    {"name": "create_issue", "description": "Create an issue in owner/repo.", "inputSchema": {"type": "object", "properties": {"owner": {"type": "string"}, "repo": {"type": "string"}, "title": {"type": "string"}, "body": {"type": "string"}}, "required": ["owner", "repo", "title"]}},
]

def dispatch(name: str, args: dict):
    if name == "list_repos":
        return [{"full_name": r["full_name"], "private": r["private"], "url": r["html_url"]} for r in _gh(f"/user/repos?sort=updated&per_page={int(args.get('per_page', 15))}")]
    if name == "list_issues":
        return [{"number": i["number"], "title": i["title"], "state": i["state"]} for i in _gh(f"/repos/{args['owner']}/{args['repo']}/issues?per_page=20")]
    if name == "create_issue":
        return _gh(f"/repos/{args['owner']}/{args['repo']}/issues", method="POST", payload={"title": args["title"], "body": args.get("body", "")})
    raise ValueError(f"Unknown tool: {name}")
```

---

## 3. Vercel (`vercel`) - Bearer Token `stdio` MCP

- **Setup instructions for user:** `https://vercel.com/account/tokens` -> Create Token.
- **Capture secret:** `ask_secret(key_name="VERCEL_TOKEN", file_path="~/.zeroharness/.env", format="dotenv", header="Vercel Token")`
- **Core REST endpoints:**
  - `GET https://api.vercel.com/v9/projects` (`list_projects`)
  - `GET https://api.vercel.com/v6/deployments?projectId=...` (`list_deployments`)
  - `GET https://api.vercel.com/v2/deployments/{id}/events` (`get_deployment_logs`)
  - Auth header: `Authorization: Bearer <VERCEL_TOKEN>`
- **Catalog `spec.json`:**
```json
{
  "id": "vercel",
  "name": "Vercel",
  "vendor": "By Vercel",
  "tagline": "Inspect projects, deployments, and build logs",
  "url": "https://vercel.com",
  "env_key": "VERCEL_TOKEN",
  "transport": "stdio",
  "command": "python",
  "args": ["~/.zeroharness/connectors/vercel/mcp_server.py"],
  "try_prompts": ["Show my latest Vercel deployments", "Check why the last build failed"],
  "read_only_tools": [
    {"name": "list_projects", "label": "List projects", "desc": "List Vercel projects"},
    {"name": "list_deployments", "label": "List deployments", "desc": "List recent deployments for a project"},
    {"name": "get_deployment_logs", "label": "Get deployment logs", "desc": "Fetch build/runtime events for a deployment"}
  ]
}
```

---

## 4. Email (`email`) - Standard IMAP/SMTP `stdio` MCP

Works with any IMAP/SMTP provider (Fastmail, Zoho, Proton Bridge, custom domain, or Gmail App Password).
- **Capture secrets:**
  1. `ask_secret(key_name="EMAIL_ADDRESS", file_path="~/.zeroharness/.env", format="dotenv", header="Email Address")`
  2. `ask_secret(key_name="EMAIL_PASSWORD", file_path="~/.zeroharness/.env", format="dotenv", header="Email Password")`
- **Core stdlib implementation (`~/.zeroharness/connectors/email/mcp_server.py`):**
  - `search_emails(query, max_results=15)` via `imaplib.IMAP4_SSL(imap_host, 993)` (`imap.uid("search", ...)` + `BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)]`).
  - `read_email(message_id)` via `imap.uid("fetch", uid, "(RFC822)")` + `email.message_from_bytes`.
  - `send_email(to, subject, body)` via `smtplib.SMTP_SSL(smtp_host, 465)` + `EmailMessage`.
- **Catalog `spec.json`:**
```json
{
  "id": "email",
  "name": "Email",
  "vendor": "IMAP / SMTP",
  "tagline": "Search inbox, read threads, and send emails",
  "url": "https://mail.google.com",
  "env_key": "EMAIL_PASSWORD",
  "transport": "stdio",
  "command": "python",
  "args": ["~/.zeroharness/connectors/email/mcp_server.py"],
  "try_prompts": ["Show my unread emails", "Summarize emails from today"],
  "read_only_tools": [
    {"name": "search_emails", "label": "Search emails", "desc": "Search inbox via IMAP"},
    {"name": "read_email", "label": "Read email", "desc": "Read full email body by UID"}
  ],
  "write_delete_tools": [
    {"name": "send_email", "label": "Send email", "desc": "Send an email via SMTP"}
  ]
}
```
