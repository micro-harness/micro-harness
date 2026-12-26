# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/tools/browser.py - Zero-dependency inbuilt CDP browser tool (inspired by agent-browser).

"""Zero-dependency inbuilt browser automation via Chrome DevTools Protocol (CDP).

Provides an `agent-browser`-style compact `@e1`, `@e2` ref workflow over
headless Chrome/Edge/Chromium using only Python stdlib (`asyncio`, `socket`,
`hashlib`, `base64`, `struct`, `json`, `urllib.request`).
"""

from __future__ import annotations

import asyncio
import atexit
import base64
import hashlib
import json
import os
import pathlib
import shutil
import socket
import struct
import subprocess
import tempfile
import time
from typing import Any
from urllib.parse import urlsplit
import urllib.request

from .base import ToolSpec

_WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"

_SNAPSHOT_JS = r"""(() => {
  const sel = 'a[href], button, input, textarea, select, [role="button"], [role="link"], [role="textbox"], [role="checkbox"], [role="radio"], [role="tab"], [tabindex]:not([tabindex="-1"])';
  const els = Array.from(document.querySelectorAll(sel));
  window.__mh_refs = {};
  const lines = [];
  let idx = 0;
  for (const el of els) {
    const rect = el.getBoundingClientRect();
    const style = window.getComputedStyle(el);
    if (style.display === 'none' || style.visibility === 'hidden' || rect.width < 1 || rect.height < 1) continue;
    idx += 1;
    const ref = '@e' + idx;
    window.__mh_refs[ref] = el;
    const tag = el.tagName.toLowerCase();
    const role = el.getAttribute('role') || (tag === 'a' ? 'link' : tag === 'button' ? 'button' : tag === 'input' ? (el.type || 'input') : tag);
    const label = (el.getAttribute('aria-label') || el.innerText || el.value || el.placeholder || el.title || '').replace(/\s+/g, ' ').trim().slice(0, 72);
    const extra = tag === 'a' && el.getAttribute('href') ? ` href="${el.getAttribute('href').slice(0, 64)}"` : '';
    lines.push(`${ref} [${role}] ${JSON.stringify(label)}${extra}`);
    if (idx >= 120) break;
  }
  return {
    title: document.title || '',
    url: location.href,
    count: idx,
    tree: lines.join('\n') || '(no interactive elements)'
  };
})()"""


def find_browser_binary() -> str | None:
    """Locate an installed Chromium, Chrome, or Edge executable."""
    env_bin = os.environ.get("MICRO_HARNESS_BROWSER_BIN", "").strip()
    if env_bin and pathlib.Path(env_bin).is_file():
        return env_bin
    for name in ("google-chrome", "chromium", "chromium-browser", "chrome", "msedge"):
        found = shutil.which(name)
        if found:
            return found
    candidates = [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
        "/usr/bin/google-chrome",
        "/usr/bin/chromium",
        "/usr/bin/chromium-browser",
    ]
    for c in candidates:
        if pathlib.Path(c).is_file():
            return c
    return None


def _pick_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class _CDPWebSocket:
    """Minimal RFC 6455 async WebSocket client for Chrome DevTools Protocol."""

    def __init__(self, ws_url: str) -> None:
        self.ws_url = ws_url
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._next_id = 0
        self._pending: dict[int, asyncio.Future[dict[str, Any]]] = {}
        self._recv_task: asyncio.Task[None] | None = None

    async def connect(self) -> None:
        parts = urlsplit(self.ws_url)
        host = parts.hostname or "127.0.0.1"
        port = parts.port or (443 if parts.scheme == "wss" else 80)
        path = parts.path + (f"?{parts.query}" if parts.query else "")
        self._reader, self._writer = await asyncio.open_connection(host, port)
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        req = (
            f"GET {path} HTTP/1.1\r\n"
            f"Host: {host}:{port}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n"
        )
        self._writer.write(req.encode("ascii"))
        await self._writer.drain()
        header = await self._reader.readuntil(b"\r\n\r\n")
        if b"101 " not in header:
            raise RuntimeError(f"WebSocket handshake failed: {header[:120]!r}")
        expected = base64.b64encode(hashlib.sha1((key + _WS_GUID).encode("ascii")).digest()).decode("ascii")
        if expected.encode("ascii") not in header:
            raise RuntimeError("Invalid Sec-WebSocket-Accept from CDP target")
        self._recv_task = asyncio.create_task(self._recv_loop())

    async def _recv_frame(self) -> tuple[int, bytes]:
        assert self._reader is not None
        b1, b2 = await self._reader.readexactly(2)
        opcode = b1 & 0x0F
        masked = bool(b2 & 0x80)
        length = b2 & 0x7F
        if length == 126:
            (length,) = struct.unpack("!H", await self._reader.readexactly(2))
        elif length == 127:
            (length,) = struct.unpack("!Q", await self._reader.readexactly(8))
        mask_key = await self._reader.readexactly(4) if masked else b""
        payload = await self._reader.readexactly(length)
        if masked:
            payload = bytes(b ^ mask_key[i % 4] for i, b in enumerate(payload))
        return opcode, payload

    async def _send_frame(self, opcode: int, data: bytes) -> None:
        assert self._writer is not None
        mask = os.urandom(4)
        n = len(data)
        header = bytearray([0x80 | (opcode & 0x0F)])
        if n < 126:
            header.append(0x80 | n)
        elif n < 65536:
            header.append(0x80 | 126)
            header.extend(struct.pack("!H", n))
        else:
            header.append(0x80 | 127)
            header.extend(struct.pack("!Q", n))
        header.extend(mask)
        masked_data = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
        self._writer.write(bytes(header) + masked_data)
        await self._writer.drain()

    async def _recv_loop(self) -> None:
        try:
            while True:
                op, payload = await self._recv_frame()
                if op == 0x8:
                    break
                if op == 0x9:
                    await self._send_frame(0xA, payload)
                    continue
                if op in (0x1, 0x2):
                    msg = json.loads(payload.decode("utf-8", errors="replace"))
                    mid = msg.get("id")
                    if isinstance(mid, int) and mid in self._pending:
                        fut = self._pending.pop(mid)
                        if not fut.done():
                            fut.set_result(msg)
        except Exception:
            pass
        finally:
            for fut in self._pending.values():
                if not fut.done():
                    fut.set_exception(RuntimeError("CDP connection closed"))
            self._pending.clear()

    async def call(self, method: str, params: dict[str, Any] | None = None, *, timeout: float = 20.0) -> dict[str, Any]:
        self._next_id += 1
        cid = self._next_id
        fut: asyncio.Future[dict[str, Any]] = asyncio.get_running_loop().create_future()
        self._pending[cid] = fut
        body = json.dumps({"id": cid, "method": method, "params": params or {}}).encode("utf-8")
        await self._send_frame(0x1, body)
        resp = await asyncio.wait_for(fut, timeout=timeout)
        if "error" in resp:
            raise RuntimeError(f"CDP {method} error: {resp['error']}")
        return resp.get("result") or {}

    async def close(self) -> None:
        if self._recv_task is not None:
            self._recv_task.cancel()
        if self._writer is not None:
            try:
                self._writer.close()
            except Exception:
                pass
        self._reader = None
        self._writer = None


class _BrowserSession:
    """Lazy headless Chrome/Edge session with @e1 ref snapshots."""

    def __init__(self, workspace_root: pathlib.Path) -> None:
        self.workspace_root = workspace_root.resolve()
        self._proc: subprocess.Popen[bytes] | None = None
        self._ws: _CDPWebSocket | None = None
        self._user_data_dir: str | None = None
        self._port: int = 0
        self.last_url: str = ""
        self.last_title: str = ""
        self.last_frame_b64: str = ""
        self.updated_at: float = 0.0
        atexit.register(self.close_sync)

    @property
    def active(self) -> bool:
        return self._ws is not None and self._proc is not None and self._proc.poll() is None

    def state_dict(self) -> dict[str, Any]:
        return {
            "active": self.active,
            "url": self.last_url,
            "title": self.last_title,
            "frame_b64": self.last_frame_b64,
            "updated_at": self.updated_at,
        }

    async def capture_live_frame(self) -> dict[str, Any]:
        if not self.active or self._ws is None:
            return self.state_dict()
        try:
            meta = await self.eval_js("({ url: location.href, title: document.title || '' })")
            if isinstance(meta, dict):
                self.last_url = str(meta.get("url") or self.last_url)
                self.last_title = str(meta.get("title") or self.last_title)
            res = await self._ws.call("Page.captureScreenshot", {"format": "jpeg", "quality": 65}, timeout=5.0)
            self.last_frame_b64 = str(res.get("data") or "")
            self.updated_at = time.time()
        except Exception:
            pass
        return self.state_dict()

    def close_sync(self) -> None:
        if self._proc is not None and self._proc.poll() is None:
            try:
                self._proc.terminate()
                self._proc.wait(timeout=2.0)
            except Exception:
                try:
                    self._proc.kill()
                except Exception:
                    pass
        self._proc = None
        if self._user_data_dir:
            shutil.rmtree(self._user_data_dir, ignore_errors=True)
            self._user_data_dir = None

    async def _ensure_started(self) -> _CDPWebSocket:
        if self._ws is not None and self._proc is not None and self._proc.poll() is None:
            return self._ws
        binary = find_browser_binary()
        if not binary:
            raise RuntimeError("No Chrome/Edge/Chromium binary found (set MICRO_HARNESS_BROWSER_BIN).")

        self._port = _pick_free_port()
        self._user_data_dir = tempfile.mkdtemp(prefix="mh_browser_")
        args = [
            binary,
            "--headless=new",
            f"--remote-debugging-port={self._port}",
            f"--user-data-dir={self._user_data_dir}",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-gpu",
            "about:blank",
        ]
        self._proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        ws_url = ""
        deadline = time.monotonic() + 12.0
        while time.monotonic() < deadline:
            if self._proc.poll() is not None:
                raise RuntimeError("Browser exited unexpectedly during startup.")
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{self._port}/json/list", timeout=1.0) as r:
                    targets = json.loads(r.read().decode("utf-8"))
                pages = [t for t in targets if t.get("type") == "page" and t.get("webSocketDebuggerUrl")]
                if pages:
                    ws_url = str(pages[0]["webSocketDebuggerUrl"])
                    break
            except Exception:
                await asyncio.sleep(0.15)
        if not ws_url:
            raise RuntimeError("Timed out waiting for CDP target WebSocket URL.")

        self._ws = _CDPWebSocket(ws_url)
        await self._ws.connect()
        await self._ws.call("Page.enable")
        await self._ws.call("Runtime.enable")
        return self._ws

    async def eval_js(self, expr: str) -> Any:
        ws = await self._ensure_started()
        res = await ws.call(
            "Runtime.evaluate",
            {"expression": expr, "returnByValue": True, "awaitPromise": True},
        )
        exc = res.get("exceptionDetails")
        if exc:
            raise RuntimeError(f"JS error: {exc.get('text') or exc}")
        return (res.get("result") or {}).get("value")

    async def snapshot(self) -> str:
        data = await self.eval_js(_SNAPSHOT_JS)
        if not isinstance(data, dict):
            return str(data)
        return f"Title: {data.get('title', '')}\nURL: {data.get('url', '')}\nRefs ({data.get('count', 0)}):\n{data.get('tree', '')}"

    async def open(self, url: str) -> str:
        u = url.strip()
        if not u:
            raise ValueError("url is required for action='open'")
        if "://" not in u:
            u = "https://" + u
        ws = await self._ensure_started()
        await ws.call("Page.navigate", {"url": u})
        for _ in range(30):
            state = await self.eval_js("document.readyState")
            if state in ("interactive", "complete"):
                break
            await asyncio.sleep(0.15)
        await asyncio.sleep(0.25)
        return await self.snapshot()

    async def click(self, target: str) -> str:
        js = f"""(() => {{
          const t = {json.dumps(target)};
          const el = (window.__mh_refs && window.__mh_refs[t]) || document.querySelector(t);
          if (!el) return 'ERR: element not found: ' + t;
          el.scrollIntoView({{block: 'center'}});
          el.click();
          return 'clicked ' + t;
        }})()"""
        out = str(await self.eval_js(js))
        await asyncio.sleep(0.25)
        return out

    async def fill(self, target: str, text: str) -> str:
        js = f"""(() => {{
          const t = {json.dumps(target)};
          const val = {json.dumps(text)};
          const el = (window.__mh_refs && window.__mh_refs[t]) || document.querySelector(t);
          if (!el) return 'ERR: element not found: ' + t;
          el.focus();
          el.value = val;
          el.dispatchEvent(new Event('input', {{bubbles: true}}));
          el.dispatchEvent(new Event('change', {{bubbles: true}}));
          return 'filled ' + t;
        }})()"""
        return str(await self.eval_js(js))

    async def press(self, key: str) -> str:
        ws = await self._ensure_started()
        await ws.call("Input.dispatchKeyEvent", {"type": "keyDown", "key": key})
        await ws.call("Input.dispatchKeyEvent", {"type": "keyUp", "key": key})
        await asyncio.sleep(0.2)
        return f"pressed {key}"

    async def read(self, selector: str = "") -> str:
        if selector.strip():
            js = f"(() => {{ const el = document.querySelector({json.dumps(selector)}); return el ? el.innerText : 'ERR: selector not found'; }})()"
        else:
            js = "document.body ? document.body.innerText.slice(0, 12000) : ''"
        return str(await self.eval_js(js))

    async def screenshot(self, path: str = "") -> str:
        ws = await self._ensure_started()
        res = await ws.call("Page.captureScreenshot", {"format": "png"})
        raw = base64.b64decode(str(res["data"]))
        if path.strip():
            out = (self.workspace_root / path).resolve()
        else:
            out = self.workspace_root / ".micro_harness_data" / f"screenshot_{int(time.time())}.png"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(raw)
        return f"Saved screenshot ({len(raw)} bytes) to {out}"

    async def close(self) -> str:
        if self._ws is not None:
            await self._ws.close()
            self._ws = None
        self.close_sync()
        self.last_url = ""
        self.last_title = ""
        self.last_frame_b64 = ""
        self.updated_at = time.time()
        return "browser closed"


_SHARED_SESSIONS: dict[str, _BrowserSession] = {}


def get_shared_browser_session(workspace_root: pathlib.Path) -> _BrowserSession:
    key = str(workspace_root.resolve())
    sess = _SHARED_SESSIONS.get(key)
    if sess is None:
        sess = _BrowserSession(workspace_root)
        _SHARED_SESSIONS[key] = sess
    return sess


def make_browser_tools(
    workspace_root: pathlib.Path,
    *,
    event_bus: Any = None,
    run_id: str = "",
    agent_id: str = "",
    session_id: str = "",
    shared: bool = True,
) -> tuple[ToolSpec, ...]:
    """Expose a single unified `browser` ToolSpec powered by headless Chrome/Edge CDP."""
    sess = get_shared_browser_session(workspace_root) if shared else _BrowserSession(workspace_root)

    async def _emit_frame() -> None:
        state = await sess.capture_live_frame()
        if event_bus is not None and state.get("frame_b64"):
            from ..core.types import StreamEvent

            await event_bus.emit(
                StreamEvent(
                    type="browser.frame",
                    run_id=run_id,
                    agent_id=agent_id,
                    session_id=session_id,
                    data=state,
                    durable=False,
                )
            )

    async def browser(
        action: str = "snapshot",
        url: str = "",
        ref: str = "",
        selector: str = "",
        text: str = "",
        key: str = "",
        script: str = "",
        path: str = "",
    ) -> str:
        """Control the inbuilt headless Chrome/Edge browser via CDP (`open`, `snapshot`, `click`, `fill`, `press`, `read`, `eval`, `screenshot`, `back`, `forward`, `reload`, `close`)."""
        act = (action or "snapshot").strip().lower()
        target = ref.strip() or selector.strip()
        try:
            if act == "open":
                res = await sess.open(url)
                await _emit_frame()
                return res
            if act == "snapshot":
                res = await sess.snapshot()
                await _emit_frame()
                return res
            if act == "click":
                res = await sess.click(target)
                await _emit_frame()
                return res
            if act == "fill":
                res = await sess.fill(target, text)
                await _emit_frame()
                return res
            if act == "press":
                res = await sess.press(key or "Enter")
                await _emit_frame()
                return res
            if act == "read":
                return await sess.read(selector)
            if act == "eval":
                val = await sess.eval_js(script)
                return json.dumps(val, ensure_ascii=False) if not isinstance(val, str) else val
            if act == "screenshot":
                res = await sess.screenshot(path)
                await _emit_frame()
                return res
            if act == "back":
                await sess.eval_js("history.back()")
                await asyncio.sleep(0.25)
                res = await sess.snapshot()
                await _emit_frame()
                return res
            if act == "forward":
                await sess.eval_js("history.forward()")
                await asyncio.sleep(0.25)
                res = await sess.snapshot()
                await _emit_frame()
                return res
            if act == "reload":
                await sess.eval_js("location.reload()")
                await asyncio.sleep(0.3)
                res = await sess.snapshot()
                await _emit_frame()
                return res
            if act == "close":
                res = await sess.close()
                if event_bus is not None:
                    from ..core.types import StreamEvent

                    await event_bus.emit(
                        StreamEvent(
                            type="browser.frame",
                            run_id=run_id,
                            agent_id=agent_id,
                            session_id=session_id,
                            data=sess.state_dict(),
                            durable=False,
                        )
                    )
                return res
            return "ERROR: action must be open|snapshot|click|fill|press|read|eval|screenshot|back|forward|reload|close"
        except Exception as exc:
            return f"ERROR: {exc}"

    return (
        ToolSpec(
            name="browser",
            fn=browser,
            description=(
                "Inbuilt headless Chrome/Edge browser via CDP (`agent-browser` ref workflow). "
                "Actions: open(url), snapshot(), click(ref/selector), fill(ref/selector, text), "
                "press(key), read(selector?), eval(script), screenshot(path?), back, forward, reload, close."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": [
                            "open",
                            "snapshot",
                            "click",
                            "fill",
                            "press",
                            "read",
                            "eval",
                            "screenshot",
                            "back",
                            "forward",
                            "reload",
                            "close",
                        ],
                    },
                    "url": {"type": "string"},
                    "ref": {"type": "string", "description": "Element ref from snapshot, e.g. @e1"},
                    "selector": {"type": "string", "description": "CSS selector"},
                    "text": {"type": "string"},
                    "key": {"type": "string"},
                    "script": {"type": "string"},
                    "path": {"type": "string"},
                },
                "required": ["action"],
            },
            timeout_seconds=45.0,
            access="exec",
            defer_loading=True,
        ),
    )
