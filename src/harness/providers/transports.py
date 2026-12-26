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
import json
import random
import threading
import time
from typing import Any
import urllib.error
import urllib.request

from ..core.types import Message, Role, ToolCall, Usage
from .base import ModelChunk, ModelProvider, ModelResponse, ProviderProfile

_SENTINEL = object()
_RETRYABLE_HTTP_CODES = {429, 500, 502, 503, 504}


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
            req = urllib.request.Request(
                url,
                data=json.dumps(payload).encode("utf-8"),
                headers=headers,
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    for raw in resp:
                        line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
                        if not _send(line):
                            return
            except Exception as exc:
                _send(exc)
            finally:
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
    thinking = delta.get("reasoning_content") or ""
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


_EXTENDED_REASONING_HINTS = (
    "nemotron", "opus", "sonnet", "fable", "claude-4", "claude-5",
    "o1", "o3", "o4", "r1", "qwq", "qwen3", "qwen4",
    "deepseek-reasoner", "thinking", "reasoning", "gemini-2.5", "gemini-3",
)


def supported_efforts_for_model(model_spec: str) -> tuple[str, ...]:
    """Return supported effort levels for a model."""
    low = (model_spec or "").lower()
    if any(h in low for h in _EXTENDED_REASONING_HINTS):
        return ("off", "low", "medium", "high", "xhigh", "max")
    return ("off", "low", "medium", "high")


class OpenAICompatTransport(_BaseTransport):
    """Shared incremental SSE transport covering ~200+ OpenAI-compatible providers."""

    def __init__(
        self,
        profile: ProviderProfile,
        model_id: str,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        timeout: float = 600.0,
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
            elif m.images:
                blocks: list[dict[str, Any]] = []
                if m.content:
                    blocks.append({"type": "text", "text": m.content})
                for url in m.images:
                    blocks.append({"type": "image_url", "image_url": {"url": url}})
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
                raise


class AnthropicMessagesTransport(_BaseTransport):
    """Zero-dependency native Anthropic Messages API streaming transport."""

    def __init__(
        self,
        profile: ProviderProfile,
        model_id: str,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        timeout: float = 600.0,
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
        timeout: float = 600.0,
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


def create_transport(
    profile: ProviderProfile,
    model_id: str,
    *,
    api_key: str | None = None,
    base_url: str | None = None,
) -> ModelProvider:
    if profile.transport == "anthropic":
        return AnthropicMessagesTransport(profile, model_id, api_key=api_key, base_url=base_url)
    if profile.transport == "google":
        return GoogleGenAITransport(profile, model_id, api_key=api_key, base_url=base_url)
    return OpenAICompatTransport(profile, model_id, api_key=api_key, base_url=base_url)
