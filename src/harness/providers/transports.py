# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/providers/transports.py - Shared zero-dependency incremental streaming HTTP transports for 225+ providers.

"""Shared zero-dependency incremental streaming HTTP transports for 225+ providers.

Patterns informed by:
- Lazy zero-SDK transport (never eagerly import vendor SDKs;
  x-api-key vs. Bearer auth detection for Anthropic endpoints)
- True incremental SSE streaming via `loop.call_soon_threadsafe` + `asyncio.Queue`
  so UIs/TUIs receive every token delta immediately with zero external deps.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
import http.client
import io
import json
import random
import ssl
import threading
import time
from typing import Any
import urllib.error
import urllib.parse
import urllib.request

from ..core.types import Message, Role, ToolCall, Usage
from .base import ModelChunk, ModelProvider, ModelResponse, ProviderProfile

_SENTINEL = object()
_RETRYABLE_HTTP_CODES = {429, 500, 502, 503, 504}
_SSL_CONTEXT = ssl.create_default_context()


class _KeepAlivePool:
    """Zero-dependency thread-safe HTTP/HTTPS keep-alive connection pool.

    Eliminates repeated TCP + TLS 1.3 handshakes across multi-turn LLM tool loops.
    """

    def __init__(self, *, max_per_host: int = 4, idle_ttl_s: float = 45.0) -> None:
        self._max_per_host = max_per_host
        self._idle_ttl_s = idle_ttl_s
        self._lock = threading.Lock()
        self._pool: dict[tuple[str, str, int], list[tuple[float, http.client.HTTPConnection]]] = {}

    def acquire(self, scheme: str, host: str, port: int, timeout: float) -> tuple[http.client.HTTPConnection, bool]:
        key = (scheme, host, port)
        now = time.monotonic()
        with self._lock:
            bucket = self._pool.get(key)
            while bucket:
                ts, conn = bucket.pop()
                if (now - ts) <= self._idle_ttl_s and conn.sock is not None:
                    conn.timeout = timeout
                    try:
                        conn.sock.settimeout(timeout)
                    except OSError:
                        pass
                    return conn, True
                try:
                    conn.close()
                except Exception:
                    pass
        if scheme == "https":
            return http.client.HTTPSConnection(host, port, timeout=timeout, context=_SSL_CONTEXT), False
        return http.client.HTTPConnection(host, port, timeout=timeout), False

    def release(self, scheme: str, host: str, port: int, conn: http.client.HTTPConnection) -> None:
        if conn.sock is None:
            return
        key = (scheme, host, port)
        now = time.monotonic()
        with self._lock:
            bucket = self._pool.setdefault(key, [])
            if len(bucket) < self._max_per_host:
                bucket.append((now, conn))
                return
        try:
            conn.close()
        except Exception:
            pass

    def stats(self) -> dict[str, int]:
        with self._lock:
            return {f"{k[0]}://{k[1]}:{k[2]}": len(v) for k, v in self._pool.items() if v}


_HTTP_POOL = _KeepAlivePool()


def _compute_backoff(
    attempt: int,
    *,
    initial_delay: float = 0.5,
    max_delay: float = 10.0,
    jitter_ratio: float = 0.1,
    retry_after: float | None = None,
) -> float:
    if retry_after is not None and 0.0 <= retry_after <= max_delay:
        return retry_after
    base = min(max_delay, initial_delay * (2 ** attempt))
    jitter = base * jitter_ratio * (random.random() * 2.0 - 1.0)
    return max(0.0, base + jitter)


def _parse_retry_after(exc: Exception) -> float | None:
    if isinstance(exc, urllib.error.HTTPError) and exc.headers is not None:
        raw = exc.headers.get("Retry-After")
        if raw:
            try:
                return float(raw.strip())
            except ValueError:
                return None
    return None


def _is_retryable(exc: Exception) -> bool:
    if isinstance(exc, urllib.error.HTTPError):
        if exc.code == 429 and exc.fp is not None:
            try:
                pos = exc.fp.tell()
                raw = exc.fp.read(4096)
                exc.fp.seek(pos)
                if b"captcha_required" in raw:
                    return False
            except Exception:
                pass
        return exc.code in _RETRYABLE_HTTP_CODES
    return isinstance(exc, (urllib.error.URLError, TimeoutError, ConnectionError))


async def _stream_sse_lines(
    url: str,
    headers: dict[str, str],
    payload: dict[str, Any],
    timeout: float,
    *,
    max_retries: int = 3,
    initial_delay: float = 0.5,
    max_delay: float = 10.0,
    jitter_ratio: float = 0.1,
) -> AsyncIterator[str]:
    """Yield HTTP SSE lines incrementally with bounded retry on transient errors."""
    attempt = 0
    while True:
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[Any] = asyncio.Queue(maxsize=256)
        emitted_any = False

        def _put(item: Any) -> None:
            try:
                queue.put_nowait(item)
            except asyncio.QueueFull:
                pass

        def _send(item: Any) -> bool:
            if loop.is_closed():
                return False
            try:
                loop.call_soon_threadsafe(_put, item)
                return True
            except RuntimeError:
                return False

        def _worker() -> None:
            parsed = urllib.parse.urlsplit(url)
            scheme = (parsed.scheme or "https").lower()
            host = parsed.hostname or ""
            port = parsed.port or (443 if scheme == "https" else 80)
            target = parsed.path or "/"
            if parsed.query:
                target = f"{target}?{parsed.query}"
            body_bytes = json.dumps(payload).encode("utf-8")
            req_headers = {**headers, "Connection": "keep-alive"}

            conn: http.client.HTTPConnection | None = None
            reusable = False
            try:
                for stale_try in range(2):
                    conn, reused = _HTTP_POOL.acquire(scheme, host, port, timeout)
                    try:
                        if reused and conn.sock is not None:
                            conn.sock.settimeout(min(timeout, 30.0))
                        conn.request("POST", target, body=body_bytes, headers=req_headers)
                        resp = conn.getresponse()
                        if conn.sock is not None:
                            conn.sock.settimeout(timeout)
                        break
                    except (http.client.RemoteDisconnected, http.client.BadStatusLine, ConnectionResetError, BrokenPipeError, TimeoutError):
                        try:
                            conn.close()
                        except Exception:
                            pass
                        conn = None
                        if not reused or stale_try == 1:
                            raise
                else:
                    raise RuntimeError("Failed to obtain HTTP response")

                if resp.status >= 400:
                    err_body = resp.read()
                    if not resp.will_close:
                        reusable = True
                    reason = resp.reason or ""
                    try:
                        parsed_err = json.loads(err_body.decode("utf-8", errors="replace"))
                        err_obj = parsed_err.get("error") if isinstance(parsed_err, dict) else None
                        if isinstance(err_obj, dict):
                            ecode = err_obj.get("code")
                            emsg = err_obj.get("message")
                            if ecode and emsg:
                                reason = f"{reason} [{ecode}]: {emsg}"
                            elif emsg:
                                reason = f"{reason}: {emsg}"
                        elif isinstance(err_obj, str) and err_obj:
                            reason = f"{reason}: {err_obj}"
                    except Exception:
                        snippet = err_body.decode("utf-8", errors="replace").strip()[:220]
                        if snippet:
                            reason = f"{reason}: {snippet}"
                    raise urllib.error.HTTPError(
                        url,
                        resp.status,
                        reason,
                        resp.headers,
                        io.BytesIO(err_body),
                    )

                while True:
                    raw = resp.readline()
                    if not raw:
                        reusable = not resp.will_close
                        break
                    line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
                    if not _send(line):
                        reusable = False
                        return
            except Exception as exc:
                _send(exc)
            finally:
                if conn is not None:
                    if reusable:
                        _HTTP_POOL.release(scheme, host, port, conn)
                    else:
                        try:
                            conn.close()
                        except Exception:
                            pass
                _send(_SENTINEL)

        threading.Thread(target=_worker, daemon=True).start()

        retry_exc: Exception | None = None
        while True:
            item = await queue.get()
            if item is _SENTINEL:
                break
            if isinstance(item, Exception):
                if not emitted_any and attempt < max_retries and _is_retryable(item):
                    retry_exc = item
                    break
                raise item
            emitted_any = True
            yield item

        if retry_exc is None:
            return
        delay = _compute_backoff(
            attempt,
            initial_delay=initial_delay,
            max_delay=max_delay,
            jitter_ratio=jitter_ratio,
            retry_after=_parse_retry_after(retry_exc),
        )
        attempt += 1
        await asyncio.sleep(delay)


def _parse_openai_sse_lines(lines: list[str]) -> list[ModelChunk]:
    """Batch helper kept for unit tests and offline replay."""
    state: dict[int, dict[str, Any]] = {}
    out: list[ModelChunk] = []
    for line in lines:
        chunk = _parse_openai_sse_line(line, state)
        if chunk is not None:
            out.append(chunk)
    return out


def _parse_openai_sse_line(line: str, tc_buf: dict[int, dict[str, Any]]) -> ModelChunk | None:
    if not line.startswith("data:"):
        return None
    raw = line[5:].strip()
    if not raw or raw == "[DONE]":
        return None
    obj = json.loads(raw)
    err_obj = obj.get("error")
    if err_obj:
        if isinstance(err_obj, dict):
            emsg = str(err_obj.get("message") or err_obj.get("code") or err_obj)
        else:
            emsg = str(err_obj)
        raise RuntimeError(f"Provider stream error: {emsg}")
    usage_obj = obj.get("usage")
    usage = None
    if isinstance(usage_obj, dict):
        details = usage_obj.get("prompt_tokens_details") or {}
        cached_tok = int(details.get("cached_tokens", 0) or usage_obj.get("cached_tokens", 0) or 0)
        usage = Usage(
            input_tokens=int(usage_obj.get("prompt_tokens", 0)),
            output_tokens=int(usage_obj.get("completion_tokens", 0)),
            cached_tokens=cached_tok,
        )
    choices = obj.get("choices") or []
    if not choices:
        return ModelChunk(usage=usage) if usage else None
    ch = choices[0]
    delta = ch.get("delta") or {}
    text = delta.get("content") or ""
    thinking = delta.get("reasoning_content") or delta.get("reasoning") or ""
    for tc in delta.get("tool_calls") or []:
        idx = int(tc.get("index", 0))
        slot = tc_buf.setdefault(idx, {"id": tc.get("id") or f"tc_{idx}", "name": "", "args": ""})
        if tc.get("id"):
            slot["id"] = tc["id"]
        fn = tc.get("function") or {}
        if fn.get("name"):
            slot["name"] += fn["name"]
        if fn.get("arguments"):
            slot["args"] += fn["arguments"]
    finish = ch.get("finish_reason")
    if text or thinking or finish or usage:
        tcs: list[ToolCall] = []
        if finish and tc_buf:
            for idx in sorted(tc_buf):
                slot = tc_buf[idx]
                try:
                    args = json.loads(slot["args"]) if slot["args"] else {}
                except json.JSONDecodeError:
                    args = {"_raw": slot["args"]}
                tcs.append(ToolCall(id=slot["id"], name=slot["name"], arguments=args))
            tc_buf.clear()
        return ModelChunk(
            delta=text,
            thinking=thinking,
            tool_calls=tcs,
            usage=usage,
            finish_reason=finish,
        )
    return None


def _is_local_endpoint(url: str) -> bool:
    low = (url or "").lower()
    return any(h in low for h in ("localhost", "127.0.0.1", "[::1]", "0.0.0.0"))


def _require_api_key(profile: ProviderProfile, api_key: str | None, base_url: str) -> None:
    if api_key:
        return
    if _is_local_endpoint(base_url):
        return
    if not profile.env and profile.transport != "openai_codex_responses":
        return
    env_hint = f" ({', '.join(profile.env)})" if profile.env else ""
    raise ValueError(
        f"No API key or login configured for '{profile.id}'{env_hint}. "
        "Open Providers in the sidebar to add an API key or sign in with OAuth (GitHub Copilot / OpenAI ChatGPT)."
    )


class _BaseTransport:
    async def complete(
        self,
        messages: list[Message],
        *,
        tools: list[dict[str, Any]] | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> ModelResponse:
        parts: list[str] = []
        think_parts: list[str] = []
        tcs: list[ToolCall] = []
        usage = Usage()
        finish = "stop"
        async for chunk in self.stream(messages, tools=tools, temperature=temperature, max_tokens=max_tokens):  # type: ignore[attr-defined]
            if chunk.delta:
                parts.append(chunk.delta)
            if chunk.thinking:
                think_parts.append(chunk.thinking)
            if chunk.tool_calls:
                tcs.extend(chunk.tool_calls)
            if chunk.usage:
                usage.add(chunk.usage)
            if chunk.finish_reason:
                finish = chunk.finish_reason
        return ModelResponse(
            content="".join(parts),
            thinking="".join(think_parts),
            tool_calls=tcs,
            usage=usage,
            finish_reason=finish,
        )


_CANONICAL_EFFORT_ORDER = ("off", "low", "medium", "high", "xhigh", "max")
_EFFORT_ALIASES = {
    "none": "off",
    "off": "off",
    "minimal": "low",
    "low": "low",
    "medium": "medium",
    "med": "medium",
    "high": "high",
    "xhigh": "xhigh",
    "extra_high": "xhigh",
    "max": "max",
}

_LIVE_MODEL_EFFORTS: dict[tuple[str, str], tuple[tuple[str, ...], str]] = {}


def _normalize_efforts(
    efforts: list[str] | tuple[str, ...],
    default_effort: str | None = None,
) -> tuple[tuple[str, ...], str]:
    seen: set[str] = set()
    for raw in efforts:
        mapped = _EFFORT_ALIASES.get(str(raw or "").strip().lower())
        if mapped:
            seen.add(mapped)
    ordered = tuple(e for e in _CANONICAL_EFFORT_ORDER if e in seen)
    if not ordered:
        return (("off",), "off")
    d = _EFFORT_ALIASES.get(str(default_effort or "").strip().lower(), "")
    if d not in ordered:
        for cand in ("high", "medium", "low", "off"):
            if cand in ordered:
                d = cand
                break
        else:
            d = ordered[0]
    return (ordered, d)


def record_model_efforts(
    provider_id: str,
    model_id: str,
    efforts: list[str] | tuple[str, ...],
    default_effort: str | None = None,
) -> None:
    """Record live provider-reported reasoning effort levels for a model."""
    if not provider_id or not model_id or not efforts:
        return
    _LIVE_MODEL_EFFORTS[(provider_id.strip(), model_id.strip())] = _normalize_efforts(efforts, default_effort)


def resolve_model_efforts(model_spec: str) -> tuple[tuple[str, ...], str]:
    """Return `(supported_efforts, default_effort)` tailored to a specific model.

    Precedence:
    1. Live API-reported reasoning levels (e.g. OpenAI Codex `/codex/models`)
    2. Exact model-family rules (evaluated on the model name, never vendor prefix)
    3. Built-in `catalog.json` `reasoning` flag (`ModelSpec.reasoning`)
    4. Conservative standard fallback `("off", "low", "medium", "high")`
    """
    spec = (model_spec or "").strip()
    if ":" in spec:
        provider_id, model_id = spec.split(":", 1)
    else:
        provider_id, model_id = "", spec
    provider_id = provider_id.strip()
    model_id = model_id.strip()

    live = _LIVE_MODEL_EFFORTS.get((provider_id, model_id))
    if live is not None:
        return live

    # Inspect the bare model slug (after any `org/` prefix like `thinkingmachines/inkling-2-mini`)
    bare = model_id.rsplit("/", 1)[-1].lower()
    full_low = model_id.lower()

    # Anthropic Claude families
    if any(k in bare for k in ("opus-4", "opus-5", "claude-opus", "fable")):
        return (("off", "low", "medium", "high", "xhigh", "max"), "high")
    if any(k in bare for k in ("sonnet-4", "sonnet-3.7", "3-7-sonnet", "3.7-sonnet")):
        return (("off", "low", "medium", "high", "max"), "high")
    if "haiku-4" in bare or "4-5-haiku" in bare or "4.5-haiku" in bare:
        return (("off", "low", "medium", "high"), "medium")
    if any(k in bare for k in ("claude-3-5", "claude-3.5", "claude-3-opus", "claude-3-sonnet", "claude-3-haiku")):
        return (("off",), "off")

    # OpenAI GPT-5 / GPT-6 / Codex & o-series reasoning models
    if any(k in bare for k in ("gpt-6", "gpt-5.1", "gpt-5.2", "gpt-5.3", "gpt-5.4", "codex")):
        return (("low", "medium", "high", "xhigh"), "high")
    if "gpt-5-nano" in bare or "gpt-5-mini" in bare:
        return (("low", "medium", "high"), "medium")
    if "gpt-5" in bare:
        return (("low", "medium", "high"), "high")
    if (
        bare.startswith(("o1", "o3", "o4"))
        or any(k in bare for k in ("-o1", "-o3", "-o4"))
    ):
        return (("low", "medium", "high"), "medium")
    if any(k in bare for k in ("gpt-4", "gpt-3.5", "chatgpt-4o")):
        return (("off",), "off")

    # Google Gemini families
    if "gemini-2.5-pro" in bare or "gemini-3-pro" in bare or "gemini-3.1-pro" in bare or "gemini-3.5-pro" in bare:
        return (("low", "medium", "high", "max"), "high")
    if "gemini-2.5" in bare or "gemini-3" in bare:
        return (("off", "low", "medium", "high"), "medium")
    if "gemini-1.5" in bare or ("gemini-2.0" in bare and "thinking" not in bare):
        return (("off",), "off")

    # NVIDIA Nemotron families
    if "nemotron" in bare:
        if any(k in bare for k in ("super", "ultra")):
            return (("off", "low", "medium", "high", "xhigh", "max"), "high")
        if any(k in bare for k in ("nemotron-3", "nemotron-h", "nano", "bolt")):
            return (("off", "low", "medium", "high"), "medium")
        return (("off",), "off")

    # DeepSeek families
    if "deepseek-r1" in bare or "deepseek-reasoner" in bare or bare.startswith("r1-"):
        return (("low", "medium", "high"), "high")
    if "deepseek-v3.1" in bare or "deepseek-v3.2" in bare or "deepseek-v3" in bare or "deepseek-chat" in bare:
        return (("off", "low", "medium", "high"), "medium")

    # Qwen / QwQ / Kimi / MiniMax / Step / GLM / Inkling / Grok / Magistral
    if "qwq" in bare or "kimi-k2-thinking" in bare or "kimi-k3" in bare:
        return (("low", "medium", "high"), "high")
    if any(
        k in bare
        for k in (
            "qwen3", "qwen4", "minimax-m2", "minimax-m3", "step-3", "step-5",
            "glm-4.5", "glm-4.6", "glm-5", "inkling", "grok-3-mini", "grok-4",
            "magistral", "-thinking", "-reasoning",
        )
    ):
        return (("off", "low", "medium", "high"), "medium")

    # Explicit non-reasoning open & commercial models
    if any(
        k in bare
        for k in (
            "llama-3", "llama3", "llama-4", "mistral-small", "mistral-medium", "mistral-large",
            "mixtral", "gemma-2", "gemma-3", "phi-3", "phi-4-mini", "command-r",
            "codestral", "devstral", "qwen2.5", "qwen-2.5", "starcoder",
        )
    ):
        return (("off",), "off")

    # Catalog ModelSpec.reasoning lookup (exact provider or cross-catalog)
    try:
        from .catalog import get_provider, _load_raw

        if provider_id:
            prof = get_provider(provider_id)
            if prof and model_id in prof.models:
                return (("off", "low", "medium", "high"), "medium") if prof.models[model_id].reasoning else (("off",), "off")
        raw = _load_raw()
        for pdata in raw.values():
            models = pdata.get("models") or {}
            if model_id in models:
                return (("off", "low", "medium", "high"), "medium") if bool(models[model_id].get("r", 0)) else (("off",), "off")
            for mid, minfo in models.items():
                if mid.lower() == full_low or mid.rsplit("/", 1)[-1].lower() == bare:
                    return (("off", "low", "medium", "high"), "medium") if bool(minfo.get("r", 0)) else (("off",), "off")
    except Exception:
        pass

    return (("off", "low", "medium", "high"), "medium")


def supported_efforts_for_model(model_spec: str) -> tuple[str, ...]:
    """Return supported effort levels for a model."""
    return resolve_model_efforts(model_spec)[0]


def default_effort_for_model(model_spec: str) -> str:
    """Return the default effort level for a model."""
    return resolve_model_efforts(model_spec)[1]


def _format_provider_http_error(provider_id: str, model_id: str, exc: urllib.error.HTTPError) -> str:
    """Format an upstream provider HTTP error so it clearly attributes provider + model."""
    pid = provider_id or "provider"
    mid = model_id or "unknown-model"
    code = int(getattr(exc, "code", 0) or 0)
    reason = str(getattr(exc, "reason", "") or "").strip()
    if code == 404:
        return (
            f"Upstream provider error from {pid} ({mid}): HTTP 404 Not Found. "
            "This model endpoint may be unavailable or deprecated upstream; switch models in the selector."
        )
    if code in (401, 403):
        return (
            f"Authentication error from {pid} ({mid}): HTTP {code}. "
            "Check your API key or reconnect this provider."
        )
    if code == 429:
        return (
            f"Rate limit reached on {pid} ({mid}): HTTP 429. "
            "Wait a moment or switch to another model."
        )
    if code in (500, 502, 503, 504, 529):
        detail = f": {reason}" if reason else ""
        return (
            f"Upstream {pid} service error (HTTP {code}) for {mid}{detail}. "
            "This is a provider-side issue; retry or switch models."
        )
    detail = f": {reason}" if reason else ""
    return f"Upstream provider error from {pid} ({mid}): HTTP {code}{detail}"


class OpenAICompatTransport(_BaseTransport):
    """Shared incremental SSE transport covering ~200+ OpenAI-compatible providers."""

    def __init__(
        self,
        profile: ProviderProfile,
        model_id: str,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        timeout: float = 90.0,
    ) -> None:
        self.profile = profile
        self.model_id = model_id
        self.base_url = (base_url or profile.base_url).rstrip("/")
        self.api_key = api_key or profile.resolve_api_key()
        self.timeout = timeout

    def _headers(self) -> dict[str, str]:
        h = {"Content-Type": "application/json", "Accept": "text/event-stream"}
        if self.api_key:
            h["Authorization"] = f"Bearer {self.api_key}"
        if self.profile.id == "github_copilot":
            h["Copilot-Integration-Id"] = "vscode-chat"
        return h

    def _format_messages(self, messages: list[Message]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for m in messages:
            if m.role == Role.TOOL:
                out.append({"role": "tool", "tool_call_id": m.tool_call_id or "", "content": m.content})
            elif m.tool_calls:
                entry: dict[str, Any] = {
                    "role": str(m.role),
                    "content": m.content or None,
                    "tool_calls": [
                        {
                            "id": tc.id,
                            "type": "function",
                            "function": {"name": tc.name, "arguments": json.dumps(tc.arguments)},
                        }
                        for tc in m.tool_calls
                    ],
                }
                if isinstance(m.metadata, dict) and m.metadata.get("reasoning_content"):
                    entry["reasoning_content"] = m.metadata["reasoning_content"]
                out.append(entry)
            elif m.images or m.videos:
                blocks: list[dict[str, Any]] = []
                if m.content:
                    blocks.append({"type": "text", "text": m.content})
                for url in m.images:
                    blocks.append({"type": "image_url", "image_url": {"url": url}})
                for url in m.videos:
                    blocks.append({"type": "video_url", "video_url": {"url": url}})
                out.append({"role": str(m.role), "content": blocks})
            else:
                out.append({"role": str(m.role), "content": m.content})
        return out

    async def stream(
        self,
        messages: list[Message],
        *,
        tools: list[dict[str, Any]] | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
        reasoning_effort: str | None = None,
    ) -> AsyncIterator[ModelChunk]:
        if not self.base_url:
            raise ValueError(f"Provider {self.profile.id!r} has no base_url configured.")
        _require_api_key(self.profile, self.api_key, self.base_url)
        url = f"{self.base_url}/chat/completions"
        payload: dict[str, Any] = {
            "model": self.model_id,
            "messages": self._format_messages(messages),
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        if tools:
            payload["tools"] = tools
        if temperature is not None:
            payload["temperature"] = temperature
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens
        if reasoning_effort == "off":
            payload["chat_template_kwargs"] = {"enable_thinking": False}
        elif reasoning_effort in ("low", "medium", "high", "xhigh", "max"):
            payload["reasoning_effort"] = reasoning_effort

        tc_buf: dict[int, dict[str, Any]] = {}
        emitted_any = False
        try:
            async for line in _stream_sse_lines(url, self._headers(), payload, self.timeout):
                chunk = _parse_openai_sse_line(line, tc_buf)
                if chunk is not None:
                    emitted_any = True
                    yield chunk
        except urllib.error.HTTPError as exc:
            if (
                exc.code == 400
                and not emitted_any
                and ("reasoning_effort" in payload or "chat_template_kwargs" in payload)
            ):
                payload.pop("reasoning_effort", None)
                payload.pop("chat_template_kwargs", None)
                tc_buf = {}
                async for line in _stream_sse_lines(url, self._headers(), payload, self.timeout):
                    chunk = _parse_openai_sse_line(line, tc_buf)
                    if chunk is not None:
                        yield chunk
            else:
                raise RuntimeError(_format_provider_http_error(self.profile.id, self.model_id, exc)) from exc


class AnthropicMessagesTransport(_BaseTransport):
    """Zero-dependency native Anthropic Messages API streaming transport."""

    def __init__(
        self,
        profile: ProviderProfile,
        model_id: str,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        timeout: float = 90.0,
    ) -> None:
        self.profile = profile
        self.model_id = model_id
        self.base_url = (base_url or profile.base_url or "https://api.anthropic.com").rstrip("/")
        self.api_key = api_key or profile.resolve_api_key()
        self.timeout = timeout

    def _headers(self) -> dict[str, str]:
        h = {
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
            "anthropic-version": "2023-06-01",
        }
        if self.api_key:
            # x-api-key vs. Bearer auth split
            if self.api_key.startswith("sk-ant-oat"):
                h["Authorization"] = f"Bearer {self.api_key}"
            else:
                h["x-api-key"] = self.api_key
        return h

    def _convert(self, messages: list[Message]) -> tuple[str, list[dict[str, Any]]]:
        system_parts: list[str] = []
        out: list[dict[str, Any]] = []
        for m in messages:
            if m.role == Role.SYSTEM:
                if m.content:
                    system_parts.append(m.content)
            elif m.role == Role.TOOL:
                out.append(
                    {
                        "role": "user",
                        "content": [
                            {"type": "tool_result", "tool_use_id": m.tool_call_id or "", "content": m.content}
                        ],
                    }
                )
            elif m.images:
                blocks: list[dict[str, Any]] = []
                for url in m.images:
                    if url.startswith("data:") and ";base64," in url:
                        meta, b64 = url[5:].split(";base64,", 1)
                        blocks.append(
                            {"type": "image", "source": {"type": "base64", "media_type": meta, "data": b64}}
                        )
                if m.content:
                    blocks.append({"type": "text", "text": m.content})
                out.append({"role": str(m.role), "content": blocks})
            else:
                out.append({"role": str(m.role), "content": m.content})
        return "\n\n".join(system_parts), out

    async def stream(
        self,
        messages: list[Message],
        *,
        tools: list[dict[str, Any]] | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> AsyncIterator[ModelChunk]:
        _require_api_key(self.profile, self.api_key, self.base_url)
        url = f"{self.base_url}/v1/messages"
        system_text, conv = self._convert(messages)
        payload: dict[str, Any] = {
            "model": self.model_id,
            "messages": conv,
            "max_tokens": max_tokens or 32000,
            "stream": True,
        }
        if system_text:
            payload["system"] = [
                {"type": "text", "text": system_text, "cache_control": {"type": "ephemeral"}}
            ]
        if conv:
            last_msg = dict(conv[-1])
            c = last_msg.get("content")
            if isinstance(c, str):
                last_msg["content"] = [
                    {"type": "text", "text": c, "cache_control": {"type": "ephemeral"}}
                ]
            elif isinstance(c, list) and c:
                last_blocks = [dict(b) if isinstance(b, dict) else b for b in c]
                if isinstance(last_blocks[-1], dict) and last_blocks[-1].get("type") not in ("thinking", "redacted_thinking"):
                    last_blocks[-1]["cache_control"] = {"type": "ephemeral"}
                last_msg["content"] = last_blocks
            conv = [*conv[:-1], last_msg]
            payload["messages"] = conv
        if temperature is not None:
            payload["temperature"] = temperature
        if tools:
            payload["tools"] = [
                {
                    "name": t["function"]["name"],
                    "description": t["function"].get("description", ""),
                    "input_schema": t["function"].get("parameters", {"type": "object"}),
                }
                for t in tools
            ]

        input_tokens = 0
        output_tokens = 0
        async for line in _stream_sse_lines(url, self._headers(), payload, self.timeout):
            if not line.startswith("data:"):
                continue
            raw = line[5:].strip()
            if not raw:
                continue
            ev = json.loads(raw)
            etype = ev.get("type")
            if etype == "message_start":
                u = (ev.get("message") or {}).get("usage") or {}
                input_tokens = int(u.get("input_tokens", 0))
            elif etype == "content_block_delta":
                delta = ev.get("delta") or {}
                if delta.get("type") == "text_delta" and delta.get("text"):
                    yield ModelChunk(delta=delta["text"])
                elif delta.get("type") == "thinking_delta" and delta.get("thinking"):
                    yield ModelChunk(thinking=delta["thinking"])
            elif etype == "message_delta":
                u = ev.get("usage") or {}
                output_tokens = int(u.get("output_tokens", output_tokens))
                yield ModelChunk(
                    usage=Usage(input_tokens=input_tokens, output_tokens=output_tokens),
                    finish_reason=(ev.get("delta") or {}).get("stop_reason") or "stop",
                )


class GoogleGenAITransport(_BaseTransport):
    """Zero-dependency native Google Gemini SSE streaming transport."""

    def __init__(
        self,
        profile: ProviderProfile,
        model_id: str,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        timeout: float = 90.0,
    ) -> None:
        self.profile = profile
        self.model_id = model_id
        self.base_url = (base_url or profile.base_url or "https://generativelanguage.googleapis.com/v1beta").rstrip("/")
        self.api_key = api_key or profile.resolve_api_key()
        self.timeout = timeout

    async def stream(
        self,
        messages: list[Message],
        *,
        tools: list[dict[str, Any]] | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> AsyncIterator[ModelChunk]:
        _require_api_key(self.profile, self.api_key, self.base_url)
        url = f"{self.base_url}/models/{self.model_id}:streamGenerateContent?alt=sse"
        if self.api_key:
            url += f"&key={self.api_key}"
        sys_parts: list[str] = []
        contents: list[dict[str, Any]] = []
        for m in messages:
            if m.role == Role.SYSTEM:
                if m.content:
                    sys_parts.append(m.content)
            else:
                role = "model" if m.role == Role.ASSISTANT else "user"
                contents.append({"role": role, "parts": [{"text": m.content}]})
        payload: dict[str, Any] = {"contents": contents}
        if sys_parts:
            payload["systemInstruction"] = {"parts": [{"text": "\n\n".join(sys_parts)}]}
        gen_cfg: dict[str, Any] = {}
        if temperature is not None:
            gen_cfg["temperature"] = temperature
        if max_tokens is not None:
            gen_cfg["maxOutputTokens"] = max_tokens
        if gen_cfg:
            payload["generationConfig"] = gen_cfg

        headers = {"Content-Type": "application/json", "Accept": "text/event-stream"}
        async for line in _stream_sse_lines(url, headers, payload, self.timeout):
            if not line.startswith("data:"):
                continue
            raw = line[5:].strip()
            if not raw:
                continue
            obj = json.loads(raw)
            text = ""
            for cand in obj.get("candidates") or []:
                for part in ((cand.get("content") or {}).get("parts")) or []:
                    if "text" in part:
                        text += part["text"]
            meta = obj.get("usageMetadata") or {}
            usage = None
            if meta:
                usage = Usage(
                    input_tokens=int(meta.get("promptTokenCount", 0)),
                    output_tokens=int(meta.get("candidatesTokenCount", 0)),
                )
            if text or usage:
                yield ModelChunk(delta=text, usage=usage)


class OpenAICodexResponsesTransport(_BaseTransport):
    """Zero-dependency OpenAI / ChatGPT OAuth Codex Responses API streaming transport."""

    def __init__(
        self,
        profile: ProviderProfile,
        model_id: str,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        timeout: float = 90.0,
    ) -> None:
        self.profile = profile
        self.model_id = model_id
        self.base_url = (base_url or profile.base_url or "https://chatgpt.com/backend-api/codex").rstrip("/")
        self.api_key = api_key or profile.resolve_api_key()
        self.timeout = timeout

    def _headers(self) -> dict[str, str]:
        import os
        import uuid
        from .oauth import OPENAI_CODEX_CLIENT_VERSION, OPENAI_CODEX_ORIGINATOR, _extract_chatgpt_account_id

        tok = self.api_key or os.environ.get("OPENAI_CHATGPT_OAUTH_TOKEN", "")
        acct_id = os.environ.get("OPENAI_CHATGPT_ACCOUNT_ID") or _extract_chatgpt_account_id(tok)
        h = {
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
            "originator": OPENAI_CODEX_ORIGINATOR,
            "User-Agent": f"{OPENAI_CODEX_ORIGINATOR}/{OPENAI_CODEX_CLIENT_VERSION}",
            "version": OPENAI_CODEX_CLIENT_VERSION,
            "session_id": str(uuid.uuid4()),
        }
        if tok:
            h["Authorization"] = f"Bearer {tok}"
        if acct_id:
            h["ChatGPT-Account-ID"] = acct_id
        return h

    def _build_body(
        self,
        messages: list[Message],
        *,
        tools: list[dict[str, Any]] | None = None,
        reasoning_effort: str | None = None,
    ) -> dict[str, Any]:
        sys_parts: list[str] = []
        inp: list[dict[str, Any]] = []
        for m in messages:
            if m.role == Role.SYSTEM:
                if m.content:
                    sys_parts.append(m.content)
                continue
            if m.role == Role.TOOL:
                inp.append(
                    {
                        "type": "function_call_output",
                        "call_id": m.tool_call_id or "",
                        "output": m.content or "",
                    }
                )
                continue
            if m.role == Role.ASSISTANT:
                if m.content:
                    inp.append(
                        {
                            "type": "message",
                            "role": "assistant",
                            "content": [{"type": "output_text", "text": m.content}],
                        }
                    )
                for tc in m.tool_calls or ():
                    inp.append(
                        {
                            "type": "function_call",
                            "call_id": tc.id,
                            "name": tc.name,
                            "arguments": json.dumps(tc.arguments),
                        }
                    )
                continue
            parts: list[dict[str, Any]] = []
            if m.content:
                parts.append({"type": "input_text", "text": m.content})
            for url in m.images or ():
                parts.append({"type": "input_image", "image_url": url})
            for url in m.videos or ():
                parts.append({"type": "input_video", "video_url": url})
            if not parts:
                parts.append({"type": "input_text", "text": ""})
            inp.append({"type": "message", "role": "user", "content": parts})

        payload: dict[str, Any] = {
            "model": self.model_id,
            "instructions": "\n\n".join(sys_parts) or "You are a helpful AI assistant.",
            "input": inp,
            "stream": True,
            "store": False,
        }
        if tools:
            resp_tools: list[dict[str, Any]] = []
            for t in tools:
                if isinstance(t, dict) and t.get("type") == "function" and isinstance(t.get("function"), dict):
                    fn = t["function"]
                    resp_tools.append(
                        {
                            "type": "function",
                            "name": fn.get("name", ""),
                            "description": fn.get("description", ""),
                            "parameters": fn.get("parameters", {"type": "object", "properties": {}}),
                        }
                    )
                elif isinstance(t, dict) and t.get("name"):
                    resp_tools.append(t)
            if resp_tools:
                payload["tools"] = resp_tools
        if reasoning_effort != "off":
            effort_wire = (
                "xhigh"
                if reasoning_effort == "max"
                else (reasoning_effort if reasoning_effort in ("low", "medium", "high", "xhigh") else "high")
            )
            payload["reasoning"] = {"effort": effort_wire, "summary": "detailed"}
            payload["include"] = ["reasoning.encrypted_content"]
        return payload

    async def stream(
        self,
        messages: list[Message],
        *,
        tools: list[dict[str, Any]] | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
        reasoning_effort: str | None = None,
    ) -> AsyncIterator[ModelChunk]:
        _require_api_key(self.profile, self.api_key, self.base_url)
        url = f"{self.base_url}/responses"
        payload = self._build_body(messages, tools=tools, reasoning_effort=reasoning_effort)
        pending_calls: dict[str, dict[str, str]] = {}
        emitted_calls: set[str] = set()
        seen_reasoning_part = False

        async for line in _stream_sse_lines(url, self._headers(), payload, self.timeout):
            if not line.startswith("data:"):
                continue
            raw = line[5:].strip()
            if not raw or raw == "[DONE]":
                continue
            try:
                ev = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if not isinstance(ev, dict):
                continue
            etype = str(ev.get("type") or "")
            if etype == "response.output_text.delta":
                delta = ev.get("delta") or ""
                if delta:
                    yield ModelChunk(delta=str(delta))
            elif etype == "response.reasoning_summary_part.added":
                if seen_reasoning_part:
                    yield ModelChunk(thinking="\n\n")
                seen_reasoning_part = True
            elif etype in ("response.reasoning_summary_text.delta", "response.reasoning_text.delta"):
                delta = ev.get("delta") or ""
                if delta:
                    yield ModelChunk(thinking=str(delta))
            elif etype == "response.output_item.added":
                item = ev.get("item") or {}
                if isinstance(item, dict) and item.get("type") == "function_call":
                    iid = str(item.get("id") or item.get("call_id") or "")
                    cid = str(item.get("call_id") or iid)
                    pending_calls[iid] = {"call_id": cid, "name": str(item.get("name") or ""), "args": str(item.get("arguments") or "")}
            elif etype == "response.function_call_arguments.delta":
                iid = str(ev.get("item_id") or "")
                if iid in pending_calls:
                    pending_calls[iid]["args"] += str(ev.get("delta") or "")
            elif etype == "response.output_item.done":
                item = ev.get("item") or {}
                if isinstance(item, dict) and item.get("type") == "function_call":
                    iid = str(item.get("id") or item.get("call_id") or "")
                    cid = str(item.get("call_id") or pending_calls.get(iid, {}).get("call_id") or iid)
                    name = str(item.get("name") or pending_calls.get(iid, {}).get("name") or "")
                    args_str = str(item.get("arguments") or pending_calls.get(iid, {}).get("args") or "{}")
                    if cid and cid not in emitted_calls:
                        emitted_calls.add(cid)
                        try:
                            args = json.loads(args_str) if args_str else {}
                        except json.JSONDecodeError:
                            args = {"_raw": args_str}
                        yield ModelChunk(tool_calls=[ToolCall(id=cid, name=name, arguments=args)])
            elif etype == "response.completed":
                resp_obj = ev.get("response") or {}
                u = resp_obj.get("usage") or {}
                usage = None
                if isinstance(u, dict) and u:
                    in_det = u.get("input_tokens_details") or {}
                    usage = Usage(
                        input_tokens=int(u.get("input_tokens") or 0),
                        output_tokens=int(u.get("output_tokens") or 0),
                        cached_tokens=int(in_det.get("cached_tokens") or 0) if isinstance(in_det, dict) else 0,
                    )
                yield ModelChunk(usage=usage, finish_reason="tool_calls" if emitted_calls else "stop")
            elif etype in ("response.failed", "error"):
                err = ev.get("error") or (ev.get("response") or {}).get("error") or {}
                msg = err.get("message") if isinstance(err, dict) else str(err or "OpenAI Codex stream failed")
                raise RuntimeError(str(msg))


def create_transport(
    profile: ProviderProfile,
    model_id: str,
    *,
    api_key: str | None = None,
    base_url: str | None = None,
) -> ModelProvider:
    if profile.transport == "openai_codex_responses":
        return OpenAICodexResponsesTransport(profile, model_id, api_key=api_key, base_url=base_url)
    if profile.transport == "anthropic":
        return AnthropicMessagesTransport(profile, model_id, api_key=api_key, base_url=base_url)
    if profile.transport == "google":
        return GoogleGenAITransport(profile, model_id, api_key=api_key, base_url=base_url)
    return OpenAICompatTransport(profile, model_id, api_key=api_key, base_url=base_url)
