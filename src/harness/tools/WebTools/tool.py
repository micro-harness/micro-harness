# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/tools/web.py - Zero-dependency HTTP(S) web_fetch with SSRF protection.

"""Zero-dependency HTTP(S) web_fetch with SSRF protection."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from html.parser import HTMLParser
import ipaddress
import re
import socket
from typing import Any
from urllib.parse import parse_qs, quote, unquote, urlencode, urlsplit, urlunsplit
import urllib.error
import urllib.request

from ..base import ToolSpec


_MAX_CONVERSION_DEPTH = 512
_SKIP_TAGS = frozenset({"script", "style", "noscript", "template", "iframe", "object", "embed"})
_VOID_TAGS = frozenset({"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"})


def _is_hidden(attrs_map: dict[str, str | None]) -> bool:
    if "hidden" in attrs_map:
        return True
    if (attrs_map.get("aria-hidden") or "").strip().lower() == "true":
        return True
    style = (attrs_map.get("style") or "").lower()
    return "display:none" in style.replace(" ", "") or "visibility:hidden" in style.replace(" ", "")


class _MarkdownExtractor(HTMLParser):
    """Stdlib HTML->Markdown converter using Python stdlib HTMLParser."""

    def __init__(self) -> None:
        super().__init__()
        self._skip_depth = 0
        self._depth = 0
        self._in_pre = False
        self._in_code = False
        self._link_href: str | None = None
        self._link_text: list[str] = []
        self._row_cells: list[str] = []
        self._in_cell = False
        self._cell_buf: list[str] = []
        self._out: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t not in _VOID_TAGS:
            self._depth += 1
        if self._depth > _MAX_CONVERSION_DEPTH:
            return
        attrs_map = {k.lower(): v for k, v in attrs}
        if self._skip_depth > 0 or t in _SKIP_TAGS or _is_hidden(attrs_map):
            if t not in _VOID_TAGS:
                self._skip_depth += 1
            return
        if t in ("h1", "h2", "h3", "h4", "h5", "h6"):
            self._out.append("\n\n" + "#" * int(t[1]) + " ")
        elif t in ("p", "div", "section", "article", "blockquote"):
            self._out.append("\n\n")
        elif t == "br":
            self._out.append("\n")
        elif t == "hr":
            self._out.append("\n\n---\n\n")
        elif t == "li":
            self._out.append("\n- ")
        elif t == "pre":
            self._in_pre = True
            self._out.append("\n\n```\n")
        elif t == "code" and not self._in_pre:
            self._in_code = True
            self._out.append("`")
        elif t == "a":
            self._link_href = attrs_map.get("href") or ""
            self._link_text = []
        elif t == "tr":
            self._row_cells = []
        elif t in ("th", "td"):
            self._in_cell = True
            self._cell_buf = []

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t not in _VOID_TAGS and self._depth > 0:
            self._depth -= 1
        if self._skip_depth > 0:
            if t not in _VOID_TAGS:
                self._skip_depth -= 1
            return
        if t in ("h1", "h2", "h3", "h4", "h5", "h6", "p", "blockquote"):
            self._out.append("\n\n")
        elif t == "pre":
            self._in_pre = False
            self._out.append("\n```\n\n")
        elif t == "code" and not self._in_pre and self._in_code:
            self._in_code = False
            self._out.append("`")
        elif t == "a" and self._link_href is not None:
            label = re.sub(r"\s+", " ", "".join(self._link_text)).strip()
            href = self._link_href.strip()
            chunk = f"[{label}]({href})" if (label and href and not href.startswith("javascript:")) else label
            if self._in_cell:
                self._cell_buf.append(chunk)
            else:
                self._out.append(chunk)
            self._link_href = None
            self._link_text = []
        elif t in ("th", "td") and self._in_cell:
            self._in_cell = False
            cell_txt = re.sub(r"\s+", " ", "".join(self._cell_buf)).strip().replace("|", "\\|")
            self._row_cells.append(cell_txt)
            self._cell_buf = []
        elif t == "tr" and self._row_cells:
            self._out.append("\n| " + " | ".join(self._row_cells) + " |")
            self._row_cells = []

    def handle_data(self, data: str) -> None:
        if self._skip_depth > 0 or self._depth > _MAX_CONVERSION_DEPTH:
            return
        if self._link_href is not None:
            self._link_text.append(data)
            return
        if self._in_cell:
            self._cell_buf.append(data)
            return
        if self._in_pre:
            self._out.append(data)
        else:
            collapsed = re.sub(r"[ \t\r\n]+", " ", data)
            if collapsed.strip():
                self._out.append(collapsed)

    def markdown(self) -> str:
        raw = "".join(self._out)
        raw = re.sub(r"[ \t]+\n", "\n", raw)
        raw = re.sub(r"\n{3,}", "\n\n", raw)
        return raw.strip()


def html_to_text(html: str) -> str:
    parser = _MarkdownExtractor()
    parser.feed(html)
    return parser.markdown()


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


def _normalize_url(url: str) -> str:
    parts = urlsplit(url.strip())
    path = quote(unquote(parts.path), safe="/:@!$&'()*+,;=-._~")
    query = quote(unquote(parts.query), safe="=&/:@!$'()*+,;?-._~")
    return urlunsplit((parts.scheme, parts.netloc, path, query, parts.fragment))


def make_web_fetch_tool(
    *,
    timeout_seconds: float = 20.0,
    max_bytes: int = 512_000,
    allow_private: bool = False,
) -> ToolSpec:
    """Create a `web_fetch` ToolSpec (`access="read"`)."""

    async def web_fetch(url: str) -> str:
        """Fetch a public HTTP(S) URL and return extracted text."""
        target = _normalize_url(url if allow_private else validate_public_url(url))

        def _fetch() -> str:
            req = urllib.request.Request(
                target,
                headers={
                    "User-Agent": "Mozilla/5.0 (compatible; ZeroHarness/0.4)",
                    "Accept": "text/html,application/xhtml+xml,application/json,text/plain;q=0.9,*/*;q=0.8",
                },
            )
            try:
                with urllib.request.urlopen(req, timeout=timeout_seconds) as resp:
                    ctype = resp.headers.get("Content-Type", "")
                    raw = resp.read(max_bytes).decode("utf-8", errors="replace")
                    if "html" in ctype.lower():
                        return html_to_text(raw)
                    return raw
            except urllib.error.HTTPError as exc:
                ctype = exc.headers.get("Content-Type", "") if exc.headers else ""
                raw = exc.read(max_bytes).decode("utf-8", errors="replace")
                body = html_to_text(raw) if "html" in ctype.lower() else raw
                return f"HTTP {exc.code} {exc.reason}\n{body[:4000]}".strip()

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
        defer_loading=False,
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
        defer_loading=False,
    )


class _DDGParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.results: list[dict[str, str]] = []
        self._in_title = False
        self._in_snip = False
        self._cur_href = ""
        self._cur_title: list[str] = []
        self._cur_snip: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        cls = attr_map.get("class") or ""
        if tag == "a" and "result__a" in cls:
            self._in_title = True
            self._cur_href = attr_map.get("href") or ""
            self._cur_title = []
        elif "result__snippet" in cls:
            self._in_snip = True
            self._cur_snip = []

    def handle_endtag(self, tag: str) -> None:
        if tag == "a" and self._in_title:
            self._in_title = False
            href = self._cur_href
            if "uddg=" in href:
                qs = parse_qs(urlsplit(href).query)
                if qs.get("uddg"):
                    href = unquote(qs["uddg"][0])
            href_l = href.lower()
            if (
                "duckduckgo.com/y.js" in href_l
                or "ad_domain=" in href_l
                or "bing.com/aclick" in href_l
            ):
                return
            self.results.append(
                {
                    "title": re.sub(r"\s+", " ", "".join(self._cur_title)).strip(),
                    "url": href,
                    "snippet": "",
                }
            )
        elif self._in_snip and tag in ("a", "div", "span", "td"):
            self._in_snip = False
            if self.results:
                self.results[-1]["snippet"] = re.sub(r"\s+", " ", "".join(self._cur_snip)).strip()

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self._cur_title.append(data)
        elif self._in_snip:
            self._cur_snip.append(data)


def _parse_exa_text(raw_text: str, max_results: int) -> list[dict[str, Any]]:
    """Parse Exa MCP `web_search_exa` text output into `[{title, url, snippet}]`."""
    results: list[dict[str, Any]] = []
    blocks = re.split(r"(?=^Title:\s)", raw_text.strip(), flags=re.M)
    for blk in blocks:
        blk = blk.strip()
        if not blk.startswith("Title:"):
            continue
        title = ""
        url = ""
        snippet_lines: list[str] = []
        in_hl = False
        for line in blk.splitlines():
            if line.startswith("Title:") and not title:
                title = line[6:].strip()
            elif line.startswith("URL:") and not url:
                url = line[4:].strip()
            elif line.startswith("Highlights:") or line.startswith("Text:"):
                in_hl = True
                rest = line.split(":", 1)[1].strip()
                if rest:
                    snippet_lines.append(rest)
            elif in_hl:
                snippet_lines.append(line)
        if url:
            snip = re.sub(r"\s+", " ", " ".join(snippet_lines)).strip()[:500]
            results.append({"title": title or url, "url": url, "snippet": snip})
        if len(results) >= max_results:
            break
    return results


def _decode_bing_url(href: str) -> str:
    if "bing.com/ck/a" in href:
        qs = parse_qs(urlsplit(href).query)
        u_vals = qs.get("u") or []
        if u_vals and u_vals[0].startswith("a1"):
            import base64

            b64 = u_vals[0][2:]
            b64 += "=" * (-len(b64) % 4)
            try:
                return base64.urlsafe_b64decode(b64).decode("utf-8", errors="replace")
            except Exception:
                pass
    return href


def make_builtin_web_search_tool(*, timeout_seconds: float = 15.0) -> ToolSpec:
    """Zero-dependency multi-backend web_search tool (Exa MCP -> Bing HTML -> DuckDuckGo HTML)."""

    async def _search(query: str, max_results: int) -> list[dict[str, Any]]:
        import json as _json

        def _fetch_exa() -> list[dict[str, Any]]:
            payload = _json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tools/call",
                    "params": {"name": "web_search_exa", "arguments": {"query": query, "numResults": max_results}},
                }
            ).encode("utf-8")
            req = urllib.request.Request(
                "https://mcp.exa.ai/mcp",
                data=payload,
                method="POST",
                headers={
                    "Content-Type": "application/json",
                    "Accept": "application/json, text/event-stream",
                    "User-Agent": "ZeroHarness/0.4",
                },
            )
            with urllib.request.urlopen(req, timeout=timeout_seconds) as resp:
                raw = resp.read(512_000).decode("utf-8", errors="replace")
            text_chunks: list[str] = []
            for line in raw.splitlines():
                line = line.strip()
                if line.startswith("data:"):
                    line = line[5:].strip()
                if not line.startswith("{"):
                    continue
                try:
                    obj = _json.loads(line)
                except Exception:
                    continue
                for c in (obj.get("result") or {}).get("content") or []:
                    if isinstance(c, dict) and c.get("type") == "text" and c.get("text"):
                        text_chunks.append(str(c["text"]))
            return _parse_exa_text("\n".join(text_chunks), max_results)

        def _fetch_bing() -> list[dict[str, Any]]:
            import html as _html

            url = "https://www.bing.com/search?" + urlencode({"q": query})
            req = urllib.request.Request(
                url,
                headers={
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
                    "Accept-Language": "en-US,en;q=0.9",
                },
            )
            with urllib.request.urlopen(req, timeout=timeout_seconds) as resp:
                raw = resp.read(512_000).decode("utf-8", errors="replace")
            items = re.findall(
                r'<li class="b_algo"[^>]*>.*?<h2[^>]*><a[^>]*href="([^"]+)"[^>]*>(.*?)</a></h2>.*?(?:<p[^>]*>(.*?)</p>)?',
                raw,
                re.S,
            )
            out: list[dict[str, Any]] = []
            clean = lambda s: re.sub(r"\s+", " ", _html.unescape(re.sub(r"<[^>]+>", "", s))).strip()
            for href, title, snip in items[:max_results]:
                out.append({"title": clean(title), "url": _decode_bing_url(_html.unescape(href)), "snippet": clean(snip)})
            return out

        def _fetch_ddg() -> list[dict[str, Any]]:
            url = "https://html.duckduckgo.com/html/?" + urlencode({"q": query})
            req = urllib.request.Request(
                url,
                headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36"},
            )
            with urllib.request.urlopen(req, timeout=timeout_seconds) as resp:
                if getattr(resp, "status", 200) == 202:
                    return []
                raw = resp.read(512_000).decode("utf-8", errors="replace")
            parser = _DDGParser()
            parser.feed(raw)
            return parser.results[:max_results]

        def _fetch() -> list[dict[str, Any]]:
            for backend in (_fetch_exa, _fetch_bing, _fetch_ddg):
                try:
                    res = backend()
                    if res:
                        return res
                except Exception:
                    continue
            return []

        return await asyncio.to_thread(_fetch)

    return make_web_search_tool(_search)
