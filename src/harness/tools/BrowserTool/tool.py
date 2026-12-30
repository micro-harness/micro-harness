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

from ..base import ToolSpec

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


def _xor_mask(data: bytes, mask: bytes) -> bytes:
    """Fast C-speed XOR masking for RFC 6455 WebSocket frames (stdlib-only)."""
    n = len(data)
    if n == 0:
        return b""
    reps = (n + 3) // 4
    full_mask = (mask * reps)[:n]
    return (int.from_bytes(data, "little") ^ int.from_bytes(full_mask, "little")).to_bytes(n, "little")


class _CDPWebSocket:
    """Minimal RFC 6455 async WebSocket client for Chrome DevTools Protocol."""

    def __init__(self, ws_url: str) -> None:
        self.ws_url = ws_url
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._next_id = 0
        self._pending: dict[int, asyncio.Future[dict[str, Any]]] = {}
        self._event_handlers: dict[str, list[Any]] = {}
        self._send_lock = asyncio.Lock()
        self._recv_task: asyncio.Task[None] | None = None

    def on_event(self, method: str, handler: Any) -> None:
        self._event_handlers.setdefault(method, []).append(handler)

    async def connect(self) -> None:
        parts = urlsplit(self.ws_url)
        host = parts.hostname or "127.0.0.1"
        port = parts.port or (443 if parts.scheme == "wss" else 80)
        path = parts.path + (f"?{parts.query}" if parts.query else "")
        self._reader, self._writer = await asyncio.open_connection(host, port, limit=16 * 1024 * 1024)
        sock = self._writer.get_extra_info("socket")
        if sock is not None:
            try:
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            except OSError:
                pass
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

    async def _recv_frame(self) -> tuple[bool, int, bytes]:
        assert self._reader is not None
        b1, b2 = await self._reader.readexactly(2)
        fin = bool(b1 & 0x80)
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
            payload = _xor_mask(payload, mask_key)
        return fin, opcode, payload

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
        masked_data = _xor_mask(data, mask)
        async with self._send_lock:
            self._writer.write(bytes(header) + masked_data)
            await self._writer.drain()

    async def _recv_loop(self) -> None:
        frag_op: int | None = None
        frag_buf = bytearray()
        try:
            while True:
                fin, op, payload = await self._recv_frame()
                if op == 0x8:
                    break
                if op == 0x9:
                    await self._send_frame(0xA, payload)
                    continue
                if op == 0xA:
                    continue
                if op == 0x0:
                    if frag_op is None:
                        continue
                    frag_buf.extend(payload)
                    if not fin:
                        continue
                    op = frag_op
                    payload = bytes(frag_buf)
                    frag_op = None
                    frag_buf.clear()
                elif not fin:
                    frag_op = op
                    frag_buf = bytearray(payload)
                    continue
                if op in (0x1, 0x2):
                    msg = json.loads(payload.decode("utf-8", errors="replace"))
                    mid = msg.get("id")
                    if isinstance(mid, int) and mid in self._pending:
                        fut = self._pending.pop(mid)
                        if not fut.done():
                            fut.set_result(msg)
                    else:
                        method = msg.get("method")
                        if isinstance(method, str) and method in self._event_handlers:
                            params = msg.get("params") or {}
                            for cb in list(self._event_handlers.get(method, ())):
                                try:
                                    res = cb(params)
                                    if asyncio.iscoroutine(res):
                                        asyncio.create_task(res)
                                except Exception:
                                    pass
        except Exception:
            pass
        finally:
            for fut in self._pending.values():
                if not fut.done():
                    fut.set_exception(RuntimeError("CDP connection closed"))
            self._pending.clear()

    async def fire(self, method: str, params: dict[str, Any] | None = None) -> None:
        """Send a CDP command without waiting for a response (e.g. screencastFrameAck)."""
        self._next_id += 1
        body = json.dumps({"id": self._next_id, "method": method, "params": params or {}}).encode("utf-8")
        await self._send_frame(0x1, body)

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
        self.last_frame_bytes: bytes = b""
        self._frame_seq: int = 0
        self._frame_event: asyncio.Event | None = None
        self._screencast_active: bool = False
        self.updated_at: float = 0.0
        self.viewport_width: int = 480
        self.viewport_height: int = 720
        atexit.register(self.close_sync)

    @property
    def active(self) -> bool:
        return self._ws is not None and self._proc is not None and self._proc.poll() is None

    def state_dict(self, *, include_frame: bool = True) -> dict[str, Any]:
        return {
            "active": self.active,
            "url": self.last_url,
            "title": self.last_title,
            "frame_b64": self.last_frame_b64 if include_frame else "",
            "updated_at": self.updated_at,
            "viewport_width": self.viewport_width,
            "viewport_height": self.viewport_height,
            "screencast": self._screencast_active,
        }

    def _publish_frame(self, raw_bytes: bytes, b64_str: str = "") -> None:
        if not raw_bytes:
            return
        self.last_frame_bytes = raw_bytes
        if b64_str:
            self.last_frame_b64 = b64_str
        self.updated_at = time.time()
        self._frame_seq += 1
        ev = self._frame_event
        if ev is not None:
            ev.set()
            self._frame_event = asyncio.Event()

    async def wait_next_frame(self, after_seq: int, timeout: float = 5.0) -> tuple[int, bytes]:
        if self._frame_seq > after_seq and self.last_frame_bytes:
            return self._frame_seq, self.last_frame_bytes
        if self._frame_event is None:
            self._frame_event = asyncio.Event()
        ev = self._frame_event
        try:
            await asyncio.wait_for(ev.wait(), timeout=timeout)
        except TimeoutError:
            pass
        return self._frame_seq, self.last_frame_bytes

    async def start_screencast(self, *, quality: int = 60, every_nth_frame: int = 1) -> None:
        if not self.active or self._ws is None:
            return
        if self._screencast_active:
            return
        ws = self._ws
        if "Page.screencastFrame" not in ws._event_handlers:
            def _on_frame(params: dict[str, Any]) -> None:
                sid = params.get("sessionId")
                # Ack FIRST so Chrome immediately starts compositing the next frame in parallel
                if sid is not None and self._ws is not None:
                    asyncio.create_task(self._ws.fire("Page.screencastFrameAck", {"sessionId": sid}))
                b64 = str(params.get("data") or "")
                if b64:
                    try:
                        raw = base64.b64decode(b64)
                        self._publish_frame(raw, b64)
                    except Exception:
                        pass

            ws.on_event("Page.screencastFrame", _on_frame)
        if "Page.frameNavigated" not in ws._event_handlers:
            def _on_nav(params: dict[str, Any]) -> None:
                frame = params.get("frame")
                if isinstance(frame, dict) and not frame.get("parentId"):
                    u = str(frame.get("url") or "")
                    if u:
                        self.last_url = u

            ws.on_event("Page.frameNavigated", _on_nav)
        try:
            await ws.call(
                "Page.startScreencast",
                {
                    "format": "jpeg",
                    "quality": quality,
                    "maxWidth": self.viewport_width,
                    "maxHeight": self.viewport_height,
                    "everyNthFrame": every_nth_frame,
                },
                timeout=5.0,
            )
            self._screencast_active = True
        except Exception:
            self._screencast_active = False

    async def stop_screencast(self) -> None:
        if not self._screencast_active:
            return
        self._screencast_active = False
        if self.active and self._ws is not None:
            try:
                await self._ws.fire("Page.stopScreencast")
            except Exception:
                pass

    async def set_viewport(self, width: int, height: int) -> None:
        w = max(320, min(1920, int(width)))
        h = max(320, min(1440, int(height)))
        changed = (w != self.viewport_width) or (h != self.viewport_height)
        self.viewport_width = w
        self.viewport_height = h
        if self.active and self._ws is not None and changed:
            await self._ws.call(
                "Emulation.setDeviceMetricsOverride",
                {
                    "width": w,
                    "height": h,
                    "deviceScaleFactor": 1,
                    "mobile": False,
                },
            )
            if self._screencast_active:
                await self.stop_screencast()
                await self.start_screencast()

    async def dispatch_mouse(
        self,
        event_type: str,
        x: float,
        y: float,
        *,
        button: str = "none",
        buttons: int = 0,
        click_count: int = 1,
    ) -> None:
        if not self.active or self._ws is None:
            return
        et = event_type if event_type in ("mouseMoved", "mousePressed", "mouseReleased") else "mouseMoved"
        cx = max(0.0, min(float(self.viewport_width), float(x)))
        cy = max(0.0, min(float(self.viewport_height), float(y)))
        btn = button if button in ("none", "left", "right", "middle") else "none"
        params: dict[str, Any] = {"type": et, "x": cx, "y": cy, "button": btn, "buttons": int(buttons)}
        if et in ("mousePressed", "mouseReleased"):
            params["clickCount"] = max(1, int(click_count))
        await self._ws.fire("Input.dispatchMouseEvent", params)

    async def click_at(self, x: float, y: float, *, button: str = "left", click_count: int = 1) -> None:
        ws = await self._ensure_started()
        cx = max(0.0, min(float(self.viewport_width), float(x)))
        cy = max(0.0, min(float(self.viewport_height), float(y)))
        btn = button if button in ("left", "right", "middle") else "left"
        await ws.fire("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": cx, "y": cy, "button": "none"})
        await ws.fire("Input.dispatchMouseEvent", {"type": "mousePressed", "x": cx, "y": cy, "button": btn, "clickCount": click_count})
        await ws.fire("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": cx, "y": cy, "button": btn, "clickCount": click_count})

    async def scroll_at(self, x: float, y: float, delta_x: float, delta_y: float) -> None:
        ws = await self._ensure_started()
        cx = max(0.0, min(float(self.viewport_width), float(x)))
        cy = max(0.0, min(float(self.viewport_height), float(y)))
        await ws.fire(
            "Input.dispatchMouseEvent",
            {
                "type": "mouseWheel",
                "x": cx,
                "y": cy,
                "deltaX": float(delta_x),
                "deltaY": float(delta_y),
            },
        )

    async def type_text(self, text: str) -> None:
        if not text:
            return
        ws = await self._ensure_started()
        await ws.fire("Input.insertText", {"text": text})

    async def press_key(self, key: str, *, modifiers: int = 0) -> None:
        ws = await self._ensure_started()
        vk_map = {
            "Enter": (13, "\r", "Enter"),
            "Backspace": (8, "", "Backspace"),
            "Tab": (9, "\t", "Tab"),
            "Escape": (27, "", "Escape"),
            "Delete": (46, "", "Delete"),
            "ArrowUp": (38, "", "ArrowUp"),
            "ArrowDown": (40, "", "ArrowDown"),
            "ArrowLeft": (37, "", "ArrowLeft"),
            "ArrowRight": (39, "", "ArrowRight"),
            "Home": (36, "", "Home"),
            "End": (35, "", "End"),
            "PageUp": (33, "", "PageUp"),
            "PageDown": (34, "", "PageDown"),
            " ": (32, " ", "Space"),
        }
        mod = int(modifiers or 0)
        if key in vk_map:
            vk, text, code = vk_map[key]
            down_params: dict[str, Any] = {
                "type": "rawKeyDown",
                "key": key,
                "code": code,
                "modifiers": mod,
                "windowsVirtualKeyCode": vk,
                "nativeVirtualKeyCode": vk,
            }
            if text and mod == 0:
                down_params["text"] = text
                down_params["unmodifiedText"] = text
            await ws.fire("Input.dispatchKeyEvent", down_params)
            if text and mod == 0:
                await ws.fire("Input.dispatchKeyEvent", {"type": "char", "text": text, "unmodifiedText": text, "key": key, "code": code, "modifiers": mod})
            await ws.fire(
                "Input.dispatchKeyEvent",
                {
                    "type": "keyUp",
                    "key": key,
                    "code": code,
                    "modifiers": mod,
                    "windowsVirtualKeyCode": vk,
                    "nativeVirtualKeyCode": vk,
                },
            )
        elif len(key) == 1 and mod == 0:
            await ws.fire("Input.insertText", {"text": key})
        elif len(key) == 1:
            vk = ord(key.upper())
            code = f"Key{key.upper()}" if key.isalpha() else ""
            await ws.fire("Input.dispatchKeyEvent", {"type": "rawKeyDown", "key": key, "code": code, "modifiers": mod, "windowsVirtualKeyCode": vk})
            await ws.fire("Input.dispatchKeyEvent", {"type": "keyUp", "key": key, "code": code, "modifiers": mod, "windowsVirtualKeyCode": vk})
        else:
            await ws.fire("Input.dispatchKeyEvent", {"type": "keyDown", "key": key, "modifiers": mod})
            await ws.fire("Input.dispatchKeyEvent", {"type": "keyUp", "key": key, "modifiers": mod})

    async def refresh_meta(self) -> dict[str, Any]:
        if not self.active or self._ws is None:
            return self.state_dict(include_frame=False)
        try:
            meta = await self.eval_js("({ url: location.href, title: document.title || '' })")
            if isinstance(meta, dict):
                self.last_url = str(meta.get("url") or self.last_url)
                self.last_title = str(meta.get("title") or self.last_title)
        except Exception:
            pass
        return self.state_dict(include_frame=False)

    async def capture_live_frame(self) -> dict[str, Any]:
        if not self.active or self._ws is None:
            return self.state_dict()
        try:
            meta = await self.eval_js("({ url: location.href, title: document.title || '' })")
            if isinstance(meta, dict):
                self.last_url = str(meta.get("url") or self.last_url)
                self.last_title = str(meta.get("title") or self.last_title)
            res = await self._ws.call("Page.captureScreenshot", {"format": "jpeg", "quality": 68}, timeout=5.0)
            b64 = str(res.get("data") or "")
            if b64:
                self._publish_frame(base64.b64decode(b64), b64)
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
            "--disable-background-timer-throttling",
            "--disable-renderer-backgrounding",
            "--disable-backgrounding-occluded-windows",
            "about:blank",
        ]
        from ...core.subproc import win_no_window_kwargs

        self._proc = subprocess.Popen(
            args,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            **win_no_window_kwargs(),
        )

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
        await self._ws.call(
            "Emulation.setDeviceMetricsOverride",
            {
                "width": self.viewport_width,
                "height": self.viewport_height,
                "deviceScaleFactor": 1,
                "mobile": False,
            },
        )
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
            from ...core.paths import project_data_dir

            out = project_data_dir(self.workspace_root) / f"screenshot_{int(time.time())}.png"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(raw)
        return f"Saved screenshot ({len(raw)} bytes) to {out}"

    async def close(self) -> str:
        await self.stop_screencast()
        if self._ws is not None:
            await self._ws.close()
            self._ws = None
        self.close_sync()
        self.last_url = ""
        self.last_title = ""
        self.last_frame_b64 = ""
        self.last_frame_bytes = b""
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
            from ...core.types import StreamEvent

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
                    from ...core.types import StreamEvent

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
