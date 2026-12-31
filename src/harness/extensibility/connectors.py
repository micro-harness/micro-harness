# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/extensibility/connectors.py - Built-in connectors (beta), account state, permissions, and plugin scaffolding.

"""Built-in connectors (beta), persistent connector accounts, tool permissions, and plugin scaffolding."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import html
import json
import os
import pathlib
import re
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from typing import Any

from ..core.paths import default_env_path, default_storage_dir
from ..providers.oauth import upsert_dotenv_values

BUILTIN_CONNECTORS: dict[str, dict[str, Any]] = {}


def _default_permissions(meta: dict[str, Any] | None) -> dict[str, str]:
    perms: dict[str, str] = {}
    if not meta:
        return perms
    for t in meta.get("read_only_tools") or ():
        perms[t["name"]] = "allow"
    for t in meta.get("write_delete_tools") or ():
        perms[t["name"]] = "ask"
    return perms


class ConnectorStore:
    """Persistent store for user connectors synced with ExtensionRegistry MCPs."""

    def __init__(self, storage_dir: pathlib.Path | None = None) -> None:
        self.storage_dir = pathlib.Path(storage_dir) if storage_dir is not None else default_storage_dir()
        self.path = self.storage_dir / "connectors.json"

    def _load(self) -> dict[str, dict[str, Any]]:
        if not self.path.is_file():
            return {}
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                return {str(k): v for k, v in raw.items() if isinstance(v, dict)}
        except Exception:
            pass
        return {}

    def _save(self, items: dict[str, dict[str, Any]]) -> None:
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(items, indent=2), encoding="utf-8")

    def list_connectors(self) -> list[dict[str, Any]]:
        items = self._load()
        out: list[dict[str, Any]] = []
        now = time.time()
        for cid, rec in items.items():
            expires_at = float(rec.get("expires_at") or 0)
            status = str(rec.get("status") or "connected")
            if status == "connected" and expires_at > 0 and now >= expires_at:
                status = "expired"
            builtin = BUILTIN_CONNECTORS.get(cid, {})
            out.append(
                {
                    **builtin,
                    **rec,
                    "id": cid,
                    "status": status,
                    "beta": True,
                }
            )
        return out

    def list_catalog(self) -> list[dict[str, Any]]:
        """Return built-in connectors (e.g. Gmail) merged with user connection state."""
        saved = self._load()
        now = time.time()
        out: list[dict[str, Any]] = []
        for cid, meta in BUILTIN_CONNECTORS.items():
            rec = saved.get(cid)
            status = "disconnected"
            account_label = ""
            if rec:
                expires_at = float(rec.get("expires_at") or 0)
                status = str(rec.get("status") or "connected")
                if status == "connected" and expires_at > 0 and now >= expires_at:
                    status = "expired"
                account_label = str(rec.get("account_label") or "")
            out.append(
                {
                    "id": cid,
                    "name": meta["name"],
                    "vendor": meta["vendor"],
                    "tagline": meta["tagline"],
                    "url": (rec or {}).get("url") or meta["url"],
                    "logo_url": meta["logo_url"],
                    "verified": bool(meta.get("verified")),
                    "beta": True,
                    "added": rec is not None,
                    "status": status,
                    "account_label": account_label,
                }
            )
        return out

    def get_detail(self, connector_id: str) -> dict[str, Any]:
        slug = connector_id.strip().lower()
        saved = self._load()
        rec = saved.get(slug)
        base_id = slug.split("-")[0] if slug not in BUILTIN_CONNECTORS and slug.split("-")[0] in BUILTIN_CONNECTORS else slug
        meta = BUILTIN_CONNECTORS.get(base_id)
        if rec is None and meta is None:
            raise KeyError(f"Connector {connector_id!r} not found")

        now = time.time()
        status = "disconnected"
        if rec:
            expires_at = float(rec.get("expires_at") or 0)
            status = str(rec.get("status") or "connected")
            if status == "connected" and expires_at > 0 and now >= expires_at:
                status = "expired"

        perms = _default_permissions(meta)
        if rec and isinstance(rec.get("permissions"), dict):
            perms.update({str(k): str(v) for k, v in rec["permissions"].items()})

        return {
            "id": slug,
            "name": (rec or {}).get("name") or (meta or {}).get("name") or slug,
            "vendor": (rec or {}).get("vendor") or (meta or {}).get("vendor") or "Custom connector",
            "tagline": (rec or {}).get("tagline") or (meta or {}).get("tagline") or "",
            "description": (rec or {}).get("description") or (meta or {}).get("description") or f"MCP connector at {(rec or {}).get('url', '')}.",
            "url": (rec or {}).get("url") or (meta or {}).get("url") or "",
            "logo_url": (rec or {}).get("logo_url") or (meta or {}).get("logo_url") or "",
            "env_key": (rec or {}).get("env_key") or (meta or {}).get("env_key") or "",
            "account_label": (rec or {}).get("account_label") or "",
            "has_token": bool((rec or {}).get("has_token")),
            "verified": bool((meta or {}).get("verified")),
            "beta": True,
            "added": rec is not None,
            "status": status,
            "sign_in_required": bool((meta or {}).get("sign_in_required", True)),
            "try_prompts": list((rec or {}).get("try_prompts") or (meta or {}).get("try_prompts") or ()),
            "read_only_tools": list((rec or {}).get("read_only_tools") or (meta or {}).get("read_only_tools") or ()),
            "write_delete_tools": list((rec or {}).get("write_delete_tools") or (meta or {}).get("write_delete_tools") or ()),
            "permissions": perms,
        }

    def update_permissions(self, connector_id: str, permissions: dict[str, str]) -> dict[str, Any]:
        slug = connector_id.strip().lower()
        items = self._load()
        base_id = slug.split("-")[0] if slug not in BUILTIN_CONNECTORS and slug.split("-")[0] in BUILTIN_CONNECTORS else slug
        meta = BUILTIN_CONNECTORS.get(base_id)
        if slug not in items and meta is None:
            raise KeyError(f"Unknown connector: {connector_id}")
        rec = items.setdefault(
            slug,
            {
                "id": slug,
                "name": meta["name"] if meta else slug,
                "vendor": meta["vendor"] if meta else "Custom connector",
                "url": meta["url"] if meta else "",
                "env_key": meta["env_key"] if meta else "",
                "status": "disconnected",
                "updated_at": time.time(),
            },
        )
        cur = _default_permissions(meta)
        if isinstance(rec.get("permissions"), dict):
            cur.update({str(k): str(v) for k, v in rec["permissions"].items()})
        for k, v in permissions.items():
            if v in ("allow", "ask", "deny"):
                cur[str(k)] = v
        rec["permissions"] = cur
        rec["updated_at"] = time.time()
        self._save(items)
        return self.get_detail(slug)

    def connect(
        self,
        *,
        connector_id: str = "",
        name: str,
        url: str = "",
        vendor: str = "Custom connector",
        token: str = "",
        account_label: str = "",
        env_key: str = "",
        tagline: str = "",
        description: str = "",
        logo_url: str = "",
        try_prompts: list[str] | None = None,
        read_only_tools: list[dict[str, str]] | None = None,
        write_delete_tools: list[dict[str, str]] | None = None,
        transport: str = "",
        command: str = "",
        args: list[str] | None = None,
        extensions: Any = None,
    ) -> dict[str, Any]:
        slug = re.sub(r"[^a-z0-9_-]+", "-", (connector_id or name).strip().lower()).strip("-")
        if not slug:
            raise ValueError("Connector name is required")
        base_id = slug.split("-")[0] if slug not in BUILTIN_CONNECTORS and slug.split("-")[0] in BUILTIN_CONNECTORS else slug
        meta = BUILTIN_CONNECTORS.get(base_id)
        clean_url = (url or (meta["url"] if meta else "")).strip()
        clean_cmd = (command or "").strip()
        if not clean_url and not clean_cmd:
            raise ValueError("Remote MCP server URL or stdio command is required")

        resolved_env_key = (env_key or (meta["env_key"] if meta else "") or f"CONNECTOR_{slug.upper().replace('-', '_')}_TOKEN").strip()
        if token.strip():
            upsert_dotenv_values(default_env_path(self.storage_dir), {resolved_env_key: token.strip()})

        items = self._load()
        prev = items.get(slug, {})
        has_token = bool(token.strip() or prev.get("has_token"))
        perms = prev.get("permissions") if isinstance(prev.get("permissions"), dict) else _default_permissions(meta)
        for t in read_only_tools or ():
            if isinstance(t, dict) and t.get("name"):
                perms.setdefault(str(t["name"]), "allow")
        for t in write_delete_tools or ():
            if isinstance(t, dict) and t.get("name"):
                perms.setdefault(str(t["name"]), "ask")

        resolved_transport = (transport or ("stdio" if clean_cmd else ("sse" if clean_url.endswith("/sse") else "http"))).strip()
        rec = {
            "id": slug,
            "name": name.strip() or (meta["name"] if meta else slug),
            "vendor": vendor.strip() or (meta["vendor"] if meta else "Custom connector"),
            "tagline": tagline.strip() or prev.get("tagline") or (meta or {}).get("tagline") or "",
            "description": description.strip() or prev.get("description") or (meta or {}).get("description") or "",
            "url": clean_url or f"stdio://{clean_cmd}",
            "logo_url": logo_url.strip() or (meta or {}).get("logo_url") or prev.get("logo_url") or "",
            "env_key": resolved_env_key,
            "account_label": account_label.strip() or str(prev.get("account_label") or ""),
            "has_token": has_token,
            "transport": resolved_transport,
            "command": clean_cmd,
            "args": list(args or ()),
            "try_prompts": list(try_prompts) if try_prompts is not None else list(prev.get("try_prompts") or ()),
            "read_only_tools": list(read_only_tools) if read_only_tools is not None else list(prev.get("read_only_tools") or ()),
            "write_delete_tools": list(write_delete_tools) if write_delete_tools is not None else list(prev.get("write_delete_tools") or ()),
            "status": "connected",
            "permissions": perms,
            "updated_at": time.time(),
            "expires_at": 0,
        }
        items[slug] = rec
        self._save(items)

        if extensions is not None:
            if resolved_transport == "stdio" and clean_cmd:
                extensions.install_mcp(
                    slug,
                    command=clean_cmd,
                    args=list(args or ()),
                )
            else:
                extensions.install_mcp(
                    slug,
                    url=clean_url,
                )
        return rec

    def disconnect(self, connector_id: str, *, remove: bool = False, extensions: Any = None) -> dict[str, Any]:
        slug = connector_id.strip().lower()
        items = self._load()
        if slug not in items:
            raise KeyError(f"Unknown connector: {connector_id}")
        rec = items[slug]
        if remove:
            items.pop(slug, None)
            if extensions is not None and slug in getattr(extensions, "mcps", {}):
                extensions.mcps.pop(slug, None)
                extensions._save()
        else:
            rec["status"] = "disconnected"
            rec["updated_at"] = time.time()
            if extensions is not None and slug in getattr(extensions, "mcps", {}):
                extensions.toggle_mcp(slug, False)
        self._save(items)
        return {"ok": True, "id": slug, "removed": remove}


def create_local_plugin(
    *,
    storage_dir: pathlib.Path,
    name: str,
    description: str = "",
    instructions: str = "",
    extensions: Any = None,
) -> dict[str, Any]:
    """Scaffold a new plugin in `<storage>/extensions/<slug>` and install it."""
    slug = re.sub(r"[^a-z0-9_-]+", "-", (name or "").strip().lower()).strip("-")
    if not slug:
        raise ValueError("Plugin name is required")
    dest = pathlib.Path(storage_dir) / "extensions" / slug
    skill_dir = dest / "skills" / slug
    skill_dir.mkdir(parents=True, exist_ok=True)
    manifest = {
        "name": slug,
        "version": "0.1.0",
        "description": description.strip() or f"Custom plugin {name.strip()}",
    }
    (dest / "plugin.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    body = instructions.strip() or f"# {name.strip()}\n\nDescribe the workflow and rules for `/{slug}` here."
    skill_md = f"---\nname: {slug}\ndescription: {manifest['description']}\n---\n\n{body}\n"
    (skill_dir / "SKILL.md").write_text(skill_md, encoding="utf-8")
    if extensions is not None:
        rec = extensions.install_plugin(str(dest), name=slug)
        return rec.to_dict()
    return manifest


_OAUTH_FLOWS: dict[str, dict[str, Any]] = {}


def _read_env_value(storage_dir: pathlib.Path, key: str) -> str:
    val = os.environ.get(key, "").strip()
    if val:
        return val
    env_file = default_env_path(storage_dir)
    if env_file.is_file():
        try:
            for line in env_file.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                if k.strip() == key:
                    return v.strip().strip('"').strip("'")
        except OSError:
            pass
    return ""


async def start_connector_oauth(
    *,
    connector_id: str,
    storage_dir: pathlib.Path | None = None,
    client_id: str = "",
    client_secret: str = "",
    extensions: Any = None,
) -> dict[str, Any]:
    """Start a real Google OAuth 2.0 + PKCE localhost callback flow for Gmail."""
    st_dir = pathlib.Path(storage_dir) if storage_dir is not None else default_storage_dir()
    cid = (connector_id or "gmail").strip().lower()
    if cid != "gmail" and not cid.startswith("gmail-"):
        raise ValueError(f"OAuth flow is not configured for connector {connector_id!r}")

    if client_id.strip():
        upsert_dotenv_values(default_env_path(st_dir), {"GOOGLE_OAUTH_CLIENT_ID": client_id.strip()})
        os.environ["GOOGLE_OAUTH_CLIENT_ID"] = client_id.strip()
    if client_secret.strip():
        upsert_dotenv_values(default_env_path(st_dir), {"GOOGLE_OAUTH_CLIENT_SECRET": client_secret.strip()})
        os.environ["GOOGLE_OAUTH_CLIENT_SECRET"] = client_secret.strip()

    resolved_cid = _read_env_value(st_dir, "GOOGLE_OAUTH_CLIENT_ID")
    resolved_secret = _read_env_value(st_dir, "GOOGLE_OAUTH_CLIENT_SECRET")
    if not resolved_cid:
        return {
            "ok": False,
            "needs_client_id": True,
            "connector_id": cid,
            "message": "Enter your Google OAuth Desktop Client ID once to enable Sign in with Google.",
        }

    flow_id = f"goauth_{secrets.token_hex(8)}"
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b"=").decode("ascii")
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=").decode("ascii")
    state = secrets.token_urlsafe(16)

    flow: dict[str, Any] = {
        "flow_id": flow_id,
        "connector_id": cid,
        "status": "pending",
        "error": "",
        "account_label": "",
    }
    _OAUTH_FLOWS[flow_id] = flow

    async def _on_callback(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            req_line = await asyncio.wait_for(reader.readline(), timeout=10.0)
            while True:
                hdr = await asyncio.wait_for(reader.readline(), timeout=5.0)
                if not hdr or hdr in (b"\r\n", b"\n"):
                    break
            parts = req_line.decode("utf-8", "replace").split(" ")
            target = parts[1] if len(parts) > 1 else "/"
            parsed = urllib.parse.urlsplit(target)
            if parsed.path != "/oauth/callback":
                writer.write(b"HTTP/1.1 404 Not Found\r\nContent-Length: 9\r\n\r\nNot Found")
                await writer.drain()
                return
            qs = urllib.parse.parse_qs(parsed.query)
            err = (qs.get("error") or [""])[0]
            code = (qs.get("code") or [""])[0]
            got_state = (qs.get("state") or [""])[0]
            if err or not code or got_state != state:
                flow["status"] = "error"
                flow["error"] = err or "Invalid OAuth callback state or missing authorization code"
                body_html = f"<html><body style='font-family:sans-serif;background:#111;color:#eee;padding:40px'><h2>Sign-in failed</h2><p>{html.escape(flow['error'])}</p></body></html>"
                raw = body_html.encode("utf-8")
                writer.write(f"HTTP/1.1 400 Bad Request\r\nContent-Type: text/html\r\nContent-Length: {len(raw)}\r\n\r\n".encode() + raw)
                await writer.drain()
                return

            redirect_uri = flow["redirect_uri"]
            token_params: dict[str, str] = {
                "code": code,
                "client_id": resolved_cid,
                "code_verifier": verifier,
                "redirect_uri": redirect_uri,
                "grant_type": "authorization_code",
            }
            if resolved_secret:
                token_params["client_secret"] = resolved_secret

            def _exchange() -> tuple[dict[str, Any], str]:
                req = urllib.request.Request(
                    "https://oauth2.googleapis.com/token",
                    data=urllib.parse.urlencode(token_params).encode("utf-8"),
                    headers={"Content-Type": "application/x-www-form-urlencoded"},
                )
                with urllib.request.urlopen(req, timeout=20.0) as resp:
                    tok = json.loads(resp.read().decode("utf-8"))
                email = ""
                access_tok = str(tok.get("access_token") or "")
                if access_tok:
                    try:
                        ureq = urllib.request.Request(
                            "https://www.googleapis.com/oauth2/v2/userinfo",
                            headers={"Authorization": f"Bearer {access_tok}"},
                        )
                        with urllib.request.urlopen(ureq, timeout=15.0) as uresp:
                            uinfo = json.loads(uresp.read().decode("utf-8"))
                            email = str(uinfo.get("email") or "")
                    except Exception:
                        pass
                return tok, email

            try:
                tok_data, email = await asyncio.to_thread(_exchange)
                access_tok = str(tok_data.get("access_token") or "")
                refresh_tok = str(tok_data.get("refresh_token") or "")
                expires_in = int(tok_data.get("expires_in") or 3600)
                if not access_tok:
                    raise RuntimeError(f"Token exchange failed: {tok_data}")
                if refresh_tok:
                    upsert_dotenv_values(default_env_path(st_dir), {"GMAIL_MCP_REFRESH_TOKEN": refresh_tok})
                store = ConnectorStore(storage_dir=st_dir)
                store.connect(
                    connector_id=cid,
                    name="Gmail",
                    url=BUILTIN_CONNECTORS["gmail"]["url"],
                    vendor="By Google",
                    token=access_tok,
                    account_label=email,
                    env_key="GMAIL_MCP_TOKEN",
                    extensions=extensions,
                )
                items = store._load()
                if cid in items:
                    items[cid]["expires_at"] = time.time() + max(60, expires_in - 60)
                    store._save(items)
                flow["status"] = "completed"
                flow["account_label"] = email
                body_html = (
                    "<html><body style='font-family:sans-serif;background:#0a0a0c;color:#f5f5f7;padding:48px;text-align:center'>"
                    "<h2>Gmail connected to ZeroHarness</h2>"
                    f"<p>{html.escape(email or 'Account linked')}</p>"
                    "<p style='color:#9a9aa2'>You can close this tab and return to ZeroHarness.</p>"
                    "</body></html>"
                )
                raw = body_html.encode("utf-8")
                writer.write(f"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nContent-Length: {len(raw)}\r\n\r\n".encode() + raw)
                await writer.drain()
            except Exception as exc:
                flow["status"] = "error"
                flow["error"] = str(exc)
                raw = f"<html><body><h2>OAuth Error</h2><p>{html.escape(str(exc))}</p></body></html>".encode("utf-8")
                writer.write(f"HTTP/1.1 500 Internal Server Error\r\nContent-Type: text/html\r\nContent-Length: {len(raw)}\r\n\r\n".encode() + raw)
                await writer.drain()
        finally:
            try:
                writer.close()
            except Exception:
                pass
            srv = flow.pop("server", None)
            if srv is not None:
                srv.close()

    srv = await asyncio.start_server(_on_callback, "127.0.0.1", 0)
    port = srv.sockets[0].getsockname()[1]
    redirect_uri = f"http://127.0.0.1:{port}/oauth/callback"
    flow["redirect_uri"] = redirect_uri
    flow["server"] = srv

    auth_params = {
        "client_id": resolved_cid,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "access_type": "offline",
        "prompt": "consent",
        "scope": "openid email https://www.googleapis.com/auth/gmail.modify https://www.googleapis.com/auth/gmail.readonly",
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "state": state,
    }
    auth_url = f"https://accounts.google.com/o/oauth2/v2/auth?{urllib.parse.urlencode(auth_params)}"
    try:
        webbrowser.open(auth_url)
    except Exception:
        pass
    return {"ok": True, "flow_id": flow_id, "auth_url": auth_url, "connector_id": cid}


def get_connector_oauth_status(flow_id: str) -> dict[str, Any]:
    flow = _OAUTH_FLOWS.get(flow_id)
    if flow is None:
        return {"status": "unknown", "error": "OAuth flow not found"}
    return {
        "flow_id": flow_id,
        "connector_id": flow.get("connector_id", ""),
        "status": flow.get("status", "pending"),
        "account_label": flow.get("account_label", ""),
        "error": flow.get("error", ""),
    }
