# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/tools/web.py - Zero-dependency HTTP(S) web_fetch with SSRF protection (adapted from deepseek-harness `web-fetch-http`).

"""Zero-dependency HTTP(S) web_fetch with SSRF protection (adapted from deepseek-harness `web-fetch-http`)."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from html.parser import HTMLParser
import ipaddress
import re
import socket
from typing import Any
from urllib.parse import urlsplit
import urllib.request

from .base import ToolSpec


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._skip = 0
        self._parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ("script", "style", "noscript"):
            self._skip += 1

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style", "noscript") and self._skip > 0:
            self._skip -= 1

    def handle_data(self, data: str) -> None:
        if self._skip == 0 and data.strip():
            self._parts.append(data.strip())

    def text(self) -> str:
        raw = " ".join(self._parts)
        return re.sub(r"\s+", " ", raw).strip()


def html_to_text(html: str) -> str:
    parser = _TextExtractor()
    parser.feed(html)
    return parser.text()


def validate_public_url(url: str) -> str:
    """Reject non-http(s) schemes and private/loopback/link-local destinations (SSRF guard)."""
    parts = urlsplit(url.strip())
    if parts.scheme not in ("http", "https"):
        raise ValueError(f"SSRF_BLOCKED: unsupported URL scheme {parts.scheme!r}.")
    host = parts.hostname
    if not host:
        raise ValueError("SSRF_BLOCKED: missing hostname.")
    if host.lower() in ("localhost", "localhost.localdomain"):
        raise ValueError(f"SSRF_BLOCKED: loopback host {host!r} is forbidden.")

    try:
        ip = ipaddress.ip_address(host)
        if not ip.is_global:
            raise ValueError(f"SSRF_BLOCKED: non-public IP {ip} is forbidden.")
    except ValueError as exc:
        if str(exc).startswith("SSRF_BLOCKED"):
            raise
        try:
            infos = socket.getaddrinfo(host, None)
        except socket.gaierror:
            return url
        for info in infos:
            addr = info[4][0]
            try:
                resolved_ip = ipaddress.ip_address(addr)
                if not resolved_ip.is_global:
                    raise ValueError(f"SSRF_BLOCKED: host {host!r} resolves to non-public IP {resolved_ip}.")
            except ValueError as ip_exc:
                if str(ip_exc).startswith("SSRF_BLOCKED"):
                    raise
    return url


def make_web_fetch_tool(
    *,
    timeout_seconds: float = 20.0,
    max_bytes: int = 512_000,
    allow_private: bool = False,
) -> ToolSpec:
    """Create a `web_fetch` ToolSpec (`access="read"`)."""

    async def web_fetch(url: str) -> str:
        """Fetch a public HTTP(S) URL and return extracted text."""
        target = url if allow_private else validate_public_url(url)

        def _fetch() -> str:
            req = urllib.request.Request(target, headers={"User-Agent": "micro-harness/0.1"})
            with urllib.request.urlopen(req, timeout=timeout_seconds) as resp:
                ctype = resp.headers.get("Content-Type", "")
                raw = resp.read(max_bytes).decode("utf-8", errors="replace")
                if "html" in ctype.lower():
                    return html_to_text(raw)
                return raw

        return await asyncio.to_thread(_fetch)

    return ToolSpec(
        name="web_fetch",
        fn=web_fetch,
        description="Fetch a public HTTP(S) URL and return readable text.",
        parameters={
            "type": "object",
            "properties": {"url": {"type": "string"}},
            "required": ["url"],
        },
        timeout_seconds=timeout_seconds + 5.0,
        access="read",
    )


def make_web_search_tool(
    provider: Callable[[str, int], Awaitable[list[dict[str, Any]]] | list[dict[str, Any]]],
) -> ToolSpec:
    """Wrap any search provider callable into a `web_search` ToolSpec."""
    import inspect
    import json

    async def web_search(query: str, max_results: int = 5) -> str:
        res = provider(query, max(1, min(max_results, 20)))
        if inspect.isawaitable(res):
            res = await res
        return json.dumps({"query": query, "results": res})

    return ToolSpec(
        name="web_search",
        fn=web_search,
        description="Search the web for relevant pages and snippets.",
        parameters={
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "max_results": {"type": "integer"},
            },
            "required": ["query"],
        },
        access="read",
    )
