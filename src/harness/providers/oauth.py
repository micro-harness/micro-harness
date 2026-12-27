# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/providers/oauth.py - Zero-dependency OAuth (GitHub Copilot + OpenAI/ChatGPT) & Custom Provider Manager.

"""Zero-dependency OAuth flows (GitHub Copilot Device Flow, OpenAI/ChatGPT PKCE + Device Flow),
custom OpenAI-compatible provider storage, and safe `.env` batch persistence.
"""

from __future__ import annotations

import asyncio
import base64
from dataclasses import dataclass, field
import hashlib
import html
import json
import os
import pathlib
import re
import secrets
import time
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode, urlparse
from urllib.request import Request, urlopen

# GitHub Copilot OAuth Device Flow (RFC 8628)
GITHUB_CLIENT_ID = "Iv1.b507a08c87ecfe98"
GITHUB_DEVICE_CODE_URL = "https://github.com/login/device/code"
GITHUB_ACCESS_TOKEN_URL = "https://github.com/login/oauth/access_token"
GITHUB_COPILOT_TOKEN_URL = "https://api.github.com/copilot_internal/v2/token"
GITHUB_COPILOT_MODELS_URL = "https://api.githubcopilot.com/models"

# OpenAI / ChatGPT OAuth (PKCE + Device Flow + Codex Backend)
OPENAI_AUTH_ISSUER = "https://auth.openai.com"
OPENAI_OAUTH_CLIENT_ID = "app_EMoamEEZ73f0CkXaXp7hrann"
OPENAI_CODEX_ORIGINATOR = "codex_cli_rs"
OPENAI_CODEX_BASE_URL = "https://chatgpt.com/backend-api/codex"
OPENAI_CODEX_CLIENT_VERSION = "6.20.1"
OPENAI_OAUTH_SCOPE = "openid profile email offline_access"
OPENAI_TOKEN_URL = f"{OPENAI_AUTH_ISSUER}/oauth/token"
OPENAI_DEVICE_USER_CODE_URL = f"{OPENAI_AUTH_ISSUER}/api/accounts/deviceauth/usercode"
OPENAI_DEVICE_TOKEN_URL = f"{OPENAI_AUTH_ISSUER}/api/accounts/deviceauth/token"
OPENAI_DEVICE_VERIFICATION_URL = f"{OPENAI_AUTH_ISSUER}/codex/device"
OPENAI_CALLBACK_HOST = "localhost"
LOGIN_TIMEOUT_SECONDS = 15 * 60


def _extract_chatgpt_account_id(access_token: str, id_token: str = "") -> str:
    for tok in (access_token, id_token):
        claims = _decode_jwt_payload(tok)
        auth_block = claims.get("https://api.openai.com/auth")
        if isinstance(auth_block, dict):
            acct = auth_block.get("chatgpt_account_id")
            if isinstance(acct, str) and acct.strip():
                return acct.strip()
    return ""


def _discover_openai_codex_models_sync(access_token: str, account_id: str) -> list[dict[str, Any]]:
    """Fetch visible models for the signed-in ChatGPT account from the Codex backend."""
    if not access_token or not account_id:
        return []
    status, data = _http_get_json(
        f"{OPENAI_CODEX_BASE_URL}/models?client_version={OPENAI_CODEX_CLIENT_VERSION}",
        {
            "Authorization": f"Bearer {access_token}",
            "ChatGPT-Account-ID": account_id,
            "originator": OPENAI_CODEX_ORIGINATOR,
            "User-Agent": f"{OPENAI_CODEX_ORIGINATOR}/{OPENAI_CODEX_CLIENT_VERSION}",
            "version": OPENAI_CODEX_CLIENT_VERSION,
        },
        timeout=15.0,
    )
    if status != 200 or not isinstance(data.get("models"), list):
        return []
    out: list[dict[str, Any]] = []
    for item in data["models"]:
        if not isinstance(item, dict):
            continue
        slug = item.get("slug")
        if not isinstance(slug, str) or not slug.strip():
            continue
        if item.get("visibility") != "list":
            continue
        ctx = item.get("context_window")
        raw_efforts = item.get("supported_reasoning_levels") or item.get("supported_reasoning_efforts")
        parsed_efforts: list[str] = []
        if isinstance(raw_efforts, list):
            for entry in raw_efforts:
                if isinstance(entry, str) and entry.strip():
                    parsed_efforts.append(entry.strip().lower())
                elif isinstance(entry, dict):
                    val = entry.get("effort") or entry.get("level") or entry.get("id")
                    if isinstance(val, str) and val.strip():
                        parsed_efforts.append(val.strip().lower())
        default_eff = item.get("default_reasoning_level") or item.get("default_reasoning_effort")
        mods = item.get("input_modalities")
        out.append(
            {
                "id": slug.strip(),
                "ctx": int(ctx) if isinstance(ctx, int) and not isinstance(ctx, bool) and ctx > 0 else 272_000,
                "reasoning": bool(parsed_efforts) if raw_efforts is not None else True,
                "efforts": parsed_efforts,
                "default_effort": str(default_eff).strip().lower() if isinstance(default_eff, str) and default_eff.strip() else "",
                "supports_image": ("image" in mods) if isinstance(mods, list) else True,
            }
        )
    return out


def _register_openai_chatgpt_profile(models_info: list[Any] | None = None) -> None:
    """Register the live `openai_chatgpt` Codex Responses ProviderProfile into the catalog."""
    from .base import ModelSpec, ProviderProfile
    from .catalog import record_context_window, register_provider
    from .transports import record_model_efforts

    models: dict[str, ModelSpec] = {}
    entries = list(models_info or [])
    if not entries:
        entries = [{"id": "gpt-6-luna", "ctx": 272_000, "reasoning": True, "supports_image": True}]
    for item in entries:
        if isinstance(item, dict) and item.get("id"):
            mid = str(item["id"])
            ctx = int(item.get("ctx") or 272_000)
            models[mid] = ModelSpec(
                id=mid,
                context_window=ctx,
                max_tokens=16_384,
                reasoning=bool(item.get("reasoning", True)),
                supports_image=bool(item.get("supports_image", True)),
            )
            record_context_window("openai_chatgpt", mid, ctx)
            effs = item.get("efforts")
            if isinstance(effs, list) and effs:
                record_model_efforts(
                    "openai_chatgpt",
                    mid,
                    [str(x) for x in effs],
                    str(item.get("default_effort") or "") or None,
                )
        elif isinstance(item, str) and item.strip():
            mid = item.strip()
            models[mid] = ModelSpec(
                id=mid,
                context_window=272_000,
                max_tokens=16_384,
                reasoning=True,
                supports_image=True,
            )
            record_context_window("openai_chatgpt", mid, 272_000)
    register_provider(
        ProviderProfile(
            id="openai_chatgpt",
            name="OpenAI / ChatGPT (OAuth)",
            base_url=OPENAI_CODEX_BASE_URL,
            env=("OPENAI_CHATGPT_OAUTH_TOKEN",),
            transport="openai_codex_responses",
            models=models,
        )
    )


def _register_github_copilot_profile(model_ids: list[str] | None = None) -> None:
    """Register the live `github_copilot` OAuth ProviderProfile into the catalog."""
    from .base import ModelSpec, ProviderProfile
    from .catalog import register_provider

    ids = list(model_ids or ["gpt-4.1", "gpt-5", "claude-sonnet-4.5", "gemini-2.5-pro"])
    models = {
        mid: ModelSpec(id=mid, context_window=128_000, max_tokens=16_384, reasoning=True, supports_image=True)
        for mid in ids
        if isinstance(mid, str) and mid.strip()
    }
    register_provider(
        ProviderProfile(
            id="github_copilot",
            name="GitHub Copilot (OAuth)",
            base_url="https://api.githubcopilot.com",
            env=("GITHUB_COPILOT_TOKEN",),
            transport="openai_compat",
            models=models,
        )
    )


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _decode_jwt_payload(token: str) -> dict[str, Any]:
    parts = (token or "").split(".")
    if len(parts) < 2:
        return {}
    pad = "=" * (-len(parts[1]) % 4)
    try:
        data = base64.urlsafe_b64decode((parts[1] + pad).encode("ascii"))
        parsed = json.loads(data.decode("utf-8", errors="replace"))
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        return {}


def _http_post_json(
    url: str,
    payload: dict[str, Any],
    *,
    form_encoded: bool = False,
    headers: dict[str, str] | None = None,
    timeout: float = 20.0,
) -> tuple[int, dict[str, Any]]:
    hdrs = {"Accept": "application/json", "User-Agent": "zeroharness/0.4.0"}
    if headers:
        hdrs.update(headers)
    if form_encoded:
        body = urlencode(payload).encode("utf-8")
        hdrs["Content-Type"] = "application/x-www-form-urlencoded"
    else:
        body = json.dumps(payload).encode("utf-8")
        hdrs["Content-Type"] = "application/json"
    req = Request(url, data=body, headers=hdrs, method="POST")
    try:
        with urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return resp.status, json.loads(raw) if raw.strip() else {}
    except HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace") if exc.fp else ""
        try:
            data = json.loads(raw) if raw.strip() else {"error": str(exc)}
        except Exception:
            data = {"error": raw or str(exc)}
        return exc.code, data
    except URLError as exc:
        return 0, {"error": str(exc.reason or exc)}


def _http_get_json(url: str, headers: dict[str, str], *, timeout: float = 15.0) -> tuple[int, dict[str, Any]]:
    hdrs = {"Accept": "application/json", "User-Agent": "zeroharness/0.4.0", **headers}
    req = Request(url, headers=hdrs, method="GET")
    try:
        with urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return resp.status, json.loads(raw) if raw.strip() else {}
    except HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace") if exc.fp else ""
        try:
            data = json.loads(raw) if raw.strip() else {"error": str(exc)}
        except Exception:
            data = {"error": raw or str(exc)}
        return exc.code, data
    except URLError as exc:
        return 0, {"error": str(exc.reason or exc)}


@dataclass(slots=True)
class OAuthFlowState:
    provider_id: str
    status: str = "disconnected"  # disconnected | pending | connected | error
    mode: str = ""  # browser | device | token
    auth_url: str = ""
    verification_url: str = ""
    user_code: str = ""
    account_label: str = ""
    base_url: str = ""
    error: str = ""
    expires_at: float = 0.0
    models: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "provider_id": self.provider_id,
            "status": self.status,
            "mode": self.mode,
            "auth_url": self.auth_url,
            "verification_url": self.verification_url,
            "user_code": self.user_code,
            "account_label": self.account_label,
            "base_url": self.base_url,
            "error": self.error,
            "expires_at": self.expires_at,
            "models": list(self.models),
        }


OAUTH_PROVIDER_DEFS: tuple[dict[str, str], ...] = (
    {
        "id": "github_copilot",
        "name": "GitHub Copilot",
        "description": "Connect your GitHub Copilot account via device code to discover models.",
        "default_mode": "device",
        "catalog_id": "github_copilot",
    },
    {
        "id": "openai_chatgpt",
        "name": "OpenAI / ChatGPT",
        "description": "Connect your OpenAI / ChatGPT account via browser PKCE or device code to discover models.",
        "default_mode": "browser",
        "catalog_id": "openai_chatgpt",
    },
)


class OAuthProviderManager:
    """Manages OAuth sign-in, token persistence, refresh, and live model discovery for OAuth providers."""

    def __init__(self, storage_dir: pathlib.Path | None = None) -> None:
        base = pathlib.Path(storage_dir) if storage_dir else (pathlib.Path.cwd() / ".micro_harness_data")
        self._dir = base / "oauth"
        self._states: dict[str, OAuthFlowState] = {
            p["id"]: OAuthFlowState(provider_id=p["id"]) for p in OAUTH_PROVIDER_DEFS
        }
        self._tasks: dict[str, asyncio.Task[Any]] = {}
        self._callback_servers: dict[str, asyncio.AbstractServer] = {}
        self._load_saved()

    def _cred_path(self, provider_id: str) -> pathlib.Path:
        safe = re.sub(r"[^a-z0-9_-]+", "_", provider_id.lower())
        return self._dir / f"{safe}.json"

    def _load_saved(self) -> None:
        for pdef in OAUTH_PROVIDER_DEFS:
            pid = pdef["id"]
            p = self._cred_path(pid)
            if not p.is_file():
                continue
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(data, dict) and data.get("access_token"):
                    st = self._states[pid]
                    st.status = "connected"
                    st.account_label = str(data.get("account_label") or data.get("email") or "Connected account")
                    st.base_url = str(data.get("base_url") or "")
                    st.expires_at = float(data.get("expires_at") or 0.0)
                    st.models = list(data.get("models") or [])
                    self._apply_env_token(pid, data)
            except Exception:
                pass

    def _save_creds(self, provider_id: str, data: dict[str, Any]) -> None:
        self._dir.mkdir(parents=True, exist_ok=True)
        self._cred_path(provider_id).write_text(json.dumps(data, indent=2), encoding="utf-8")
        self._apply_env_token(provider_id, data)

    def _apply_env_token(self, provider_id: str, data: dict[str, Any]) -> None:
        tok = str(data.get("api_token") or data.get("access_token") or "")
        if not tok:
            return
        if provider_id == "github_copilot":
            os.environ["GITHUB_COPILOT_TOKEN"] = tok
            os.environ.setdefault("GITHUB_TOKEN", str(data.get("access_token") or tok))
            _register_github_copilot_profile(list(data.get("models") or []))
        elif provider_id == "openai_chatgpt":
            os.environ["OPENAI_CHATGPT_OAUTH_TOKEN"] = tok
            acct_id = str(data.get("account_id") or _extract_chatgpt_account_id(tok, str(data.get("id_token") or "")))
            if acct_id:
                os.environ["OPENAI_CHATGPT_ACCOUNT_ID"] = acct_id
            _register_openai_chatgpt_profile(data.get("models_meta") or data.get("models") or [])

    def list_providers(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for pdef in OAUTH_PROVIDER_DEFS:
            st = self._states[pdef["id"]]
            out.append({**pdef, **st.to_dict()})
        return out

    def get_state(self, provider_id: str) -> dict[str, Any] | None:
        for pdef in OAUTH_PROVIDER_DEFS:
            if pdef["id"] == provider_id:
                return {**pdef, **self._states[provider_id].to_dict()}
        return None

    async def cancel_login(self, provider_id: str) -> None:
        task = self._tasks.pop(provider_id, None)
        if task is not None and not task.done():
            task.cancel()
        srv = self._callback_servers.pop(provider_id, None)
        if srv is not None:
            srv.close()
            try:
                await srv.wait_closed()
            except Exception:
                pass

    async def disconnect(self, provider_id: str) -> dict[str, Any]:
        if provider_id not in self._states:
            raise KeyError(f"Unknown OAuth provider: {provider_id}")
        await self.cancel_login(provider_id)
        self._cred_path(provider_id).unlink(missing_ok=True)
        if provider_id == "github_copilot":
            os.environ.pop("GITHUB_COPILOT_TOKEN", None)
        elif provider_id == "openai_chatgpt":
            os.environ.pop("OPENAI_CHATGPT_OAUTH_TOKEN", None)
            os.environ.pop("OPENAI_CHATGPT_ACCOUNT_ID", None)
        self._states[provider_id] = OAuthFlowState(provider_id=provider_id, status="disconnected")
        return self.get_state(provider_id) or {}

    async def start_login(
        self,
        provider_id: str,
        *,
        mode: str | None = None,
        token: str | None = None,
        base_url: str | None = None,
    ) -> dict[str, Any]:
        if provider_id not in self._states:
            raise KeyError(f"Unknown OAuth provider: {provider_id}")
        await self.cancel_login(provider_id)
        if provider_id == "github_copilot":
            return await self._start_github_copilot_device()
        if provider_id == "openai_chatgpt":
            chosen = (mode or "browser").strip().lower()
            if chosen == "device":
                return await self._start_openai_device()
            return await self._start_openai_browser_pkce()
        raise KeyError(f"Unsupported OAuth provider: {provider_id}")

    async def refresh(self, provider_id: str) -> dict[str, Any]:
        """Refresh credentials and re-discover models for a connected OAuth provider."""
        if provider_id not in self._states:
            raise KeyError(f"Unknown OAuth provider: {provider_id}")
        if provider_id == "openai_chatgpt":
            cred_path = self._cred_path("openai_chatgpt")
            if not cred_path.is_file():
                raise ValueError("OpenAI / ChatGPT is not connected")
            data = json.loads(cred_path.read_text(encoding="utf-8"))
            access_tok = str(data.get("access_token") or "")
            refresh_tok = str(data.get("refresh_token") or "")
            id_tok = str(data.get("id_token") or "")
            st = self._states["openai_chatgpt"]
            if refresh_tok and float(data.get("expires_at") or 0) < (time.time() + 300):
                t_status, tok = await asyncio.to_thread(
                    _http_post_json,
                    OPENAI_TOKEN_URL,
                    {
                        "grant_type": "refresh_token",
                        "client_id": OPENAI_OAUTH_CLIENT_ID,
                        "refresh_token": refresh_tok,
                    },
                    form_encoded=True,
                )
                if t_status == 200 and tok.get("access_token"):
                    access_tok = str(tok["access_token"])
                    refresh_tok = str(tok.get("refresh_token") or refresh_tok)
                    id_tok = str(tok.get("id_token") or id_tok)
                    data["access_token"] = access_tok
                    data["refresh_token"] = refresh_tok
                    data["id_token"] = id_tok
                    data["expires_at"] = time.time() + float(tok.get("expires_in") or 3600)
            acct_id = str(data.get("account_id") or _extract_chatgpt_account_id(access_tok, id_tok))
            data["account_id"] = acct_id
            discovered = await asyncio.to_thread(_discover_openai_codex_models_sync, access_tok, acct_id)
            if discovered:
                data["models_meta"] = discovered
                data["models"] = [m["id"] for m in discovered]
                st.models = list(data["models"])
            self._save_creds("openai_chatgpt", data)
            st.status = "connected"
            st.error = ""
            return self.get_state("openai_chatgpt") or {}
        return self.get_state(provider_id) or {}

    async def _start_github_copilot_device(self) -> dict[str, Any]:
        st = self._states["github_copilot"]
        status, data = await asyncio.to_thread(
            _http_post_json,
            GITHUB_DEVICE_CODE_URL,
            {"client_id": GITHUB_CLIENT_ID, "scope": "read:user"},
            form_encoded=True,
        )
        if status != 200 or not data.get("device_code") or not data.get("user_code"):
            st.status = "error"
            st.error = str(data.get("error_description") or data.get("error") or f"GitHub device flow failed (HTTP {status})")
            return self.get_state("github_copilot") or {}

        device_code = str(data["device_code"])
        user_code = str(data["user_code"])
        verify_url = str(data.get("verification_uri") or "https://github.com/login/device")
        interval = max(5.0, float(data.get("interval") or 5))
        expires_in = float(data.get("expires_in") or 900)

        st.status = "pending"
        st.mode = "device"
        st.verification_url = verify_url
        st.auth_url = verify_url
        st.user_code = user_code
        st.error = ""
        st.expires_at = time.time() + expires_in

        async def _poll() -> None:
            poll_interval = interval
            deadline = time.time() + expires_in
            while time.time() < deadline:
                await asyncio.sleep(poll_interval)
                code, resp = await asyncio.to_thread(
                    _http_post_json,
                    GITHUB_ACCESS_TOKEN_URL,
                    {
                        "client_id": GITHUB_CLIENT_ID,
                        "device_code": device_code,
                        "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                    },
                    form_encoded=True,
                )
                err = str(resp.get("error") or "")
                if err == "authorization_pending":
                    continue
                if err == "slow_down":
                    poll_interval += 5.0
                    continue
                if err:
                    st.status = "error"
                    st.error = str(resp.get("error_description") or err)
                    return
                gh_token = str(resp.get("access_token") or "")
                if not gh_token:
                    continue

                # Exchange GitHub OAuth token for Copilot API token + user info
                c_status, cop_data = await asyncio.to_thread(
                    _http_get_json,
                    GITHUB_COPILOT_TOKEN_URL,
                    {"Authorization": f"token {gh_token}", "Editor-Version": "vscode/1.99.0"},
                )
                api_token = str(cop_data.get("token") or gh_token) if c_status == 200 else gh_token
                _, user_info = await asyncio.to_thread(
                    _http_get_json,
                    "https://api.github.com/user",
                    {"Authorization": f"token {gh_token}"},
                )
                login_name = str(user_info.get("login") or "GitHub Copilot")
                models = await self._discover_copilot_models(api_token)
                cred_doc = {
                    "provider": "github_copilot",
                    "access_token": gh_token,
                    "api_token": api_token,
                    "account_label": login_name,
                    "expires_at": float(cop_data.get("expires_at") or (time.time() + 1800)),
                    "models": models,
                }
                self._save_creds("github_copilot", cred_doc)
                st.status = "connected"
                st.account_label = login_name
                st.user_code = ""
                st.error = ""
                st.models = models
                return
            st.status = "error"
            st.error = "GitHub Copilot sign-in timed out."

        self._tasks["github_copilot"] = asyncio.create_task(_poll())
        return self.get_state("github_copilot") or {}

    async def _discover_copilot_models(self, api_token: str) -> list[str]:
        status, data = await asyncio.to_thread(
            _http_get_json,
            GITHUB_COPILOT_MODELS_URL,
            {"Authorization": f"Bearer {api_token}", "Copilot-Integration-Id": "vscode-chat"},
        )
        if status == 200 and isinstance(data.get("data"), list):
            return [str(m["id"]) for m in data["data"] if isinstance(m, dict) and m.get("id")]
        return ["gpt-4.1", "gpt-5", "claude-sonnet-4.5", "gemini-2.5-pro"]

    async def _start_openai_browser_pkce(self) -> dict[str, Any]:
        st = self._states["openai_chatgpt"]
        state_tok = secrets.token_urlsafe(32)
        verifier = secrets.token_urlsafe(64)
        challenge = _b64url(hashlib.sha256(verifier.encode("ascii")).digest())
        loop = asyncio.get_running_loop()
        grant_fut: asyncio.Future[tuple[str, str]] = loop.create_future()

        srv: asyncio.AbstractServer | None = None
        redirect_uri = ""
        for port in (1455, 1457):
            cand_uri = f"http://{OPENAI_CALLBACK_HOST}:{port}/auth/callback"

            async def _handle_cb(
                reader: asyncio.StreamReader,
                writer: asyncio.StreamWriter,
                cb_uri: str = cand_uri,
            ) -> None:
                try:
                    raw = await asyncio.wait_for(reader.read(8192), timeout=5.0)
                    first_line = raw.decode("utf-8", errors="replace").splitlines()[0] if raw else ""
                    req_path = first_line.split(" ")[1] if len(first_line.split(" ")) >= 2 else "/"
                    parsed = urlparse(req_path)
                    qs = parse_qs(parsed.query)
                    if parsed.path != "/auth/callback":
                        body = b"Not found"
                        writer.write(b"HTTP/1.1 404 Not Found\r\nContent-Length: 9\r\n\r\n" + body)
                        await writer.drain()
                        return
                    if (qs.get("state") or [""])[0] != state_tok:
                        body = b"State mismatch"
                        writer.write(b"HTTP/1.1 400 Bad Request\r\nContent-Length: 14\r\n\r\n" + body)
                        await writer.drain()
                        return
                    err = (qs.get("error") or [""])[0]
                    if err:
                        desc = (qs.get("error_description") or [err])[0]
                        if not grant_fut.done():
                            grant_fut.set_exception(RuntimeError(desc))
                        page = f"<html><body style='font-family:sans-serif;background:#111;color:#fff;padding:40px'><h2>Sign-in failed</h2><p>{html.escape(desc)}</p></body></html>".encode()
                        writer.write(f"HTTP/1.1 400 Bad Request\r\nContent-Type: text/html\r\nContent-Length: {len(page)}\r\n\r\n".encode() + page)
                        await writer.drain()
                        return
                    code = (qs.get("code") or [""])[0]
                    if code and not grant_fut.done():
                        grant_fut.set_result((code, cb_uri))
                    page = b"<html><body style='font-family:sans-serif;background:#000000;color:#eef2f7;padding:40px'><h2 style='color:#22c55e'>Connected to ZeroHarness</h2><p>OpenAI / ChatGPT is now connected. You can close this tab.</p><script>window.close()</script></body></html>"
                    writer.write(f"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nContent-Length: {len(page)}\r\n\r\n".encode() + page)
                    await writer.drain()
                except Exception:
                    pass
                finally:
                    try:
                        writer.close()
                        await writer.wait_closed()
                    except Exception:
                        pass

            try:
                srv = await asyncio.start_server(_handle_cb, "127.0.0.1", port)
                redirect_uri = cand_uri
                break
            except OSError:
                continue

        if srv is None:
            st.status = "error"
            st.error = "Could not bind localhost callback port 1455 or 1457. Try Device Code mode."
            return self.get_state("openai_chatgpt") or {}

        self._callback_servers["openai_chatgpt"] = srv
        auth_url = f"{OPENAI_AUTH_ISSUER}/oauth/authorize?" + urlencode({
            "response_type": "code",
            "client_id": OPENAI_OAUTH_CLIENT_ID,
            "redirect_uri": redirect_uri,
            "scope": OPENAI_OAUTH_SCOPE,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "state": state_tok,
            "id_token_add_organizations": "true",
            "codex_cli_simplified_flow": "true",
            "originator": OPENAI_CODEX_ORIGINATOR,
        })
        st.status = "pending"
        st.mode = "browser"
        st.auth_url = auth_url
        st.verification_url = auth_url
        st.user_code = ""
        st.error = ""
        st.expires_at = time.time() + LOGIN_TIMEOUT_SECONDS

        async def _finish() -> None:
            try:
                code, cb_uri = await asyncio.wait_for(grant_fut, timeout=LOGIN_TIMEOUT_SECONDS)
                t_status, tok = await asyncio.to_thread(
                    _http_post_json,
                    OPENAI_TOKEN_URL,
                    {
                        "grant_type": "authorization_code",
                        "client_id": OPENAI_OAUTH_CLIENT_ID,
                        "code": code,
                        "redirect_uri": cb_uri,
                        "code_verifier": verifier,
                    },
                    form_encoded=True,
                )
                if t_status != 200 or not tok.get("access_token"):
                    st.status = "error"
                    st.error = str(tok.get("error_description") or tok.get("error") or f"Token exchange failed (HTTP {t_status})")
                    return
                access_tok = str(tok["access_token"])
                id_tok = str(tok.get("id_token") or "")
                id_claims = _decode_jwt_payload(id_tok)
                email = str(id_claims.get("email") or "ChatGPT Account")
                acct_id = _extract_chatgpt_account_id(access_tok, id_tok)
                discovered = await asyncio.to_thread(_discover_openai_codex_models_sync, access_tok, acct_id)
                models = [m["id"] for m in discovered] if discovered else ["gpt-6-luna", "gpt-5.6-luna"]
                self._save_creds(
                    "openai_chatgpt",
                    {
                        "provider": "openai_chatgpt",
                        "access_token": access_tok,
                        "refresh_token": str(tok.get("refresh_token") or ""),
                        "id_token": id_tok,
                        "account_id": acct_id,
                        "account_label": email,
                        "expires_at": time.time() + float(tok.get("expires_in") or 3600),
                        "models": models,
                        "models_meta": discovered,
                    },
                )
                st.status = "connected"
                st.account_label = email
                st.auth_url = ""
                st.error = ""
                st.models = models
            except asyncio.TimeoutError:
                st.status = "error"
                st.error = "OpenAI sign-in timed out."
            except asyncio.CancelledError:
                return
            except Exception as exc:
                st.status = "error"
                st.error = str(exc)
            finally:
                s = self._callback_servers.pop("openai_chatgpt", None)
                if s is not None:
                    s.close()
                    try:
                        await s.wait_closed()
                    except Exception:
                        pass

        self._tasks["openai_chatgpt"] = asyncio.create_task(_finish())
        return self.get_state("openai_chatgpt") or {}

    async def _start_openai_device(self) -> dict[str, Any]:
        st = self._states["openai_chatgpt"]
        status, data = await asyncio.to_thread(
            _http_post_json,
            OPENAI_DEVICE_USER_CODE_URL,
            {"client_id": OPENAI_OAUTH_CLIENT_ID},
            form_encoded=False,
        )
        if status != 200 or not data.get("user_code") or not data.get("device_auth_id"):
            st.status = "error"
            st.error = str(data.get("error") or f"OpenAI device authorization failed (HTTP {status})")
            return self.get_state("openai_chatgpt") or {}

        user_code = str(data["user_code"])
        device_auth_id = str(data["device_auth_id"])
        interval = max(5.0, float(data.get("interval") or 5))
        expires_in = float(data.get("expires_in") or 900)

        st.status = "pending"
        st.mode = "device"
        st.verification_url = OPENAI_DEVICE_VERIFICATION_URL
        st.auth_url = OPENAI_DEVICE_VERIFICATION_URL
        st.user_code = user_code
        st.error = ""
        st.expires_at = time.time() + expires_in

        async def _poll() -> None:
            deadline = time.time() + expires_in
            while time.time() < deadline:
                await asyncio.sleep(interval)
                code, resp = await asyncio.to_thread(
                    _http_post_json,
                    OPENAI_DEVICE_TOKEN_URL,
                    {"device_auth_id": device_auth_id, "user_code": user_code},
                    form_encoded=False,
                )
                if code in (403, 404, 428):
                    continue
                if code != 200:
                    st.status = "error"
                    st.error = str(resp.get("error") or f"Device poll failed (HTTP {code})")
                    return
                auth_code = str(resp.get("authorization_code") or "")
                code_verifier = str(resp.get("code_verifier") or "")
                if not auth_code:
                    continue
                t_status, tok = await asyncio.to_thread(
                    _http_post_json,
                    OPENAI_TOKEN_URL,
                    {
                        "grant_type": "authorization_code",
                        "client_id": OPENAI_OAUTH_CLIENT_ID,
                        "code": auth_code,
                        "redirect_uri": f"{OPENAI_AUTH_ISSUER}/deviceauth/callback",
                        "code_verifier": code_verifier,
                    },
                    form_encoded=True,
                )
                if t_status != 200 or not tok.get("access_token"):
                    st.status = "error"
                    st.error = str(tok.get("error") or f"Token exchange failed (HTTP {t_status})")
                    return
                access_tok = str(tok["access_token"])
                id_tok = str(tok.get("id_token") or "")
                id_claims = _decode_jwt_payload(id_tok)
                email = str(id_claims.get("email") or "ChatGPT Account")
                acct_id = _extract_chatgpt_account_id(access_tok, id_tok)
                discovered = await asyncio.to_thread(_discover_openai_codex_models_sync, access_tok, acct_id)
                models = [m["id"] for m in discovered] if discovered else ["gpt-6-luna", "gpt-5.6-luna"]
                self._save_creds(
                    "openai_chatgpt",
                    {
                        "provider": "openai_chatgpt",
                        "access_token": access_tok,
                        "refresh_token": str(tok.get("refresh_token") or ""),
                        "id_token": id_tok,
                        "account_id": acct_id,
                        "account_label": email,
                        "expires_at": time.time() + float(tok.get("expires_in") or 3600),
                        "models": models,
                        "models_meta": discovered,
                    },
                )
                st.status = "connected"
                st.account_label = email
                st.user_code = ""
                st.error = ""
                st.models = models
                return
            st.status = "error"
            st.error = "OpenAI device sign-in timed out."

        self._tasks["openai_chatgpt"] = asyncio.create_task(_poll())
        return self.get_state("openai_chatgpt") or {}


class CustomProviderStore:
    """Persists user-defined OpenAI-compatible custom providers (Ollama, LM Studio, vLLM, gateways)."""

    def __init__(self, storage_dir: pathlib.Path | None = None) -> None:
        base = pathlib.Path(storage_dir) if storage_dir else (pathlib.Path.cwd() / ".micro_harness_data")
        self._path = base / "custom_providers.json"

    def list(self) -> list[dict[str, Any]]:
        if not self._path.is_file():
            return []
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            items = data.get("providers") if isinstance(data, dict) else data
            return [p for p in (items or []) if isinstance(p, dict) and p.get("id")]
        except Exception:
            return []

    def upsert(
        self,
        *,
        provider_id: str,
        name: str,
        base_url: str,
        api_key: str = "",
        models: list[str] | None = None,
    ) -> dict[str, Any]:
        pid = re.sub(r"[^a-z0-9_-]+", "-", (provider_id or name).strip().lower()).strip("-")
        if not pid:
            raise ValueError("provider id or name is required")
        if not (base_url or "").strip().startswith(("http://", "https://")):
            raise ValueError("base_url must start with http:// or https://")
        items = [p for p in self.list() if p.get("id") != pid]
        env_var = f"{re.sub(r'[^A-Z0-9]+', '_', pid.upper())}_API_KEY"
        rec = {
            "id": pid,
            "name": (name or pid).strip(),
            "base_url": base_url.strip().rstrip("/"),
            "env": [env_var],
            "transport": "openai_compat",
            "has_api_key": bool(api_key or os.environ.get(env_var)),
            "models": [m.strip() for m in (models or []) if m.strip()],
        }
        if api_key.strip():
            os.environ[env_var] = api_key.strip()
        items.append(rec)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._path.write_text(json.dumps({"providers": items}, indent=2), encoding="utf-8")
        return rec

    def delete(self, provider_id: str) -> bool:
        items = self.list()
        kept = [p for p in items if p.get("id") != provider_id]
        if len(kept) == len(items):
            return False
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._path.write_text(json.dumps({"providers": kept}, indent=2), encoding="utf-8")
        return True


def upsert_dotenv_values(env_path: pathlib.Path, updates: dict[str, str]) -> list[str]:
    """Safely upsert/clear KEY=VALUE entries in `.env` while preserving comments and unrelated keys."""
    existing_lines: list[str] = []
    if env_path.is_file():
        existing_lines = env_path.read_text(encoding="utf-8", errors="replace").splitlines()

    applied_keys: list[str] = []
    remaining = dict(updates)
    new_lines: list[str] = []
    for line in existing_lines:
        m = re.match(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=", line)
        if m and m.group(1) in remaining:
            k = m.group(1)
            val = remaining.pop(k)
            if val == "":
                os.environ.pop(k, None)
                applied_keys.append(k)
                continue
            os.environ[k] = val
            new_lines.append(f"{k}={val}")
            applied_keys.append(k)
        else:
            new_lines.append(line)

    for k, val in remaining.items():
        if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", k):
            continue
        if val == "":
            os.environ.pop(k, None)
        else:
            os.environ[k] = val
            new_lines.append(f"{k}={val}")
        applied_keys.append(k)

    env_path.parent.mkdir(parents=True, exist_ok=True)
    env_path.write_text("\n".join(new_lines).rstrip() + "\n", encoding="utf-8")
    return applied_keys
