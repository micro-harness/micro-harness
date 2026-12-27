# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/streaming/routes/browser.py - Full-duplex WebSocket, MJPEG stream, and REST browser routes.

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import socket
import struct
from typing import Any


async def handle_browser_routes(
    server: Any,
    method: str,
    path: str,
    query: dict[str, list[str]],
    headers: dict[str, str],
    body: bytes,
    reader: asyncio.StreamReader,
    writer: asyncio.StreamWriter,
) -> bool:
    if not path.startswith("/browser/"):
        return False

    from ...tools.browser import get_shared_browser_session
    from ...tools.BrowserTool.tool import _xor_mask

    if method == "GET" and path == "/browser/ws":
        ws_key = headers.get("sec-websocket-key", "").strip()
        if not ws_key:
            await server._send_json(writer, "400 Bad Request", {"error": "Missing Sec-WebSocket-Key"})
            return True

        sock = writer.get_extra_info("socket")
        if sock is not None:
            try:
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            except OSError:
                pass

        accept = base64.b64encode(
            hashlib.sha1((ws_key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode("ascii")).digest()
        ).decode("ascii")
        handshake = (
            "HTTP/1.1 101 Switching Protocols\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Accept: {accept}\r\n\r\n"
        ).encode("ascii")
        writer.write(handshake)
        await writer.drain()

        sess = get_shared_browser_session(server.runtime._workspace_root)
        ws_write_lock = asyncio.Lock()

        async def _ws_send(opcode: int, payload: bytes) -> None:
            n = len(payload)
            hdr = bytearray([0x80 | (opcode & 0x0F)])
            if n < 126:
                hdr.append(n)
            elif n < 65536:
                hdr.append(126)
                hdr.extend(struct.pack("!H", n))
            else:
                hdr.append(127)
                hdr.extend(struct.pack("!Q", n))
            async with ws_write_lock:
                writer.write(bytes(hdr) + payload)
                await writer.drain()

        async def _ws_send_meta() -> None:
            meta = sess.state_dict(include_frame=False)
            meta["type"] = "meta"
            await _ws_send(0x1, json.dumps(meta).encode("utf-8"))

        async def _ws_recv() -> tuple[int, bytes] | None:
            frag_op: int | None = None
            frag_buf = bytearray()
            while True:
                b1, b2 = await reader.readexactly(2)
                fin = bool(b1 & 0x80)
                op = b1 & 0x0F
                masked = bool(b2 & 0x80)
                length = b2 & 0x7F
                if length == 126:
                    (length,) = struct.unpack("!H", await reader.readexactly(2))
                elif length == 127:
                    (length,) = struct.unpack("!Q", await reader.readexactly(8))
                mkey = await reader.readexactly(4) if masked else b""
                data = await reader.readexactly(length)
                if masked:
                    data = _xor_mask(data, mkey)
                if op == 0x8:
                    return None
                if op == 0x9:
                    await _ws_send(0xA, data)
                    continue
                if op == 0xA:
                    continue
                if op == 0x0:
                    if frag_op is None:
                        continue
                    frag_buf.extend(data)
                    if not fin:
                        continue
                    return frag_op, bytes(frag_buf)
                if not fin:
                    frag_op = op
                    frag_buf = bytearray(data)
                    continue
                return op, data

        if sess.active:
            await sess.start_screencast(quality=60, every_nth_frame=1)
            if not sess.last_frame_bytes:
                await sess.capture_live_frame()
        await _ws_send_meta()

        stop_ev = asyncio.Event()

        async def _pump_frames() -> None:
            seq = 0
            last_url = sess.last_url
            last_title = sess.last_title
            last_active = sess.active
            try:
                if sess.active and sess.last_frame_bytes:
                    seq = sess._frame_seq
                    await _ws_send(0x2, sess.last_frame_bytes)
                while not stop_ev.is_set():
                    next_seq, frame = await sess.wait_next_frame(seq, timeout=1.5)
                    if stop_ev.is_set():
                        break
                    if next_seq > seq and frame:
                        seq = next_seq
                        await _ws_send(0x2, frame)
                    if (
                        sess.active != last_active
                        or sess.last_url != last_url
                        or sess.last_title != last_title
                    ):
                        if sess.active and sess.last_url != last_url:
                            await sess.refresh_meta()
                        last_active = sess.active
                        last_url = sess.last_url
                        last_title = sess.last_title
                        await _ws_send_meta()
            except (ConnectionResetError, BrokenPipeError, asyncio.CancelledError, OSError):
                stop_ev.set()

        async def _pump_inputs() -> None:
            try:
                while not stop_ev.is_set():
                    item = await _ws_recv()
                    if item is None:
                        break
                    op, raw = item
                    if op != 0x1:
                        continue
                    try:
                        msg = json.loads(raw.decode("utf-8"))
                    except Exception:
                        continue
                    if not isinstance(msg, dict):
                        continue
                    act = str(msg.get("action") or "").lower()
                    if act == "mouse":
                        await sess.dispatch_mouse(
                            str(msg.get("type") or "mouseMoved"),
                            float(msg.get("x") or 0),
                            float(msg.get("y") or 0),
                            button=str(msg.get("button") or "none"),
                            buttons=int(msg.get("buttons") or 0),
                            click_count=int(msg.get("click_count") or 1),
                        )
                    elif act == "click":
                        await sess.click_at(
                            float(msg.get("x") or 0),
                            float(msg.get("y") or 0),
                            button=str(msg.get("button") or "left"),
                            click_count=int(msg.get("click_count") or 1),
                        )
                    elif act == "scroll":
                        await sess.scroll_at(
                            float(msg.get("x") or sess.viewport_width / 2),
                            float(msg.get("y") or sess.viewport_height / 2),
                            float(msg.get("delta_x") or 0),
                            float(msg.get("delta_y") or 0),
                        )
                    elif act == "type":
                        await sess.type_text(str(msg.get("text") or ""))
                    elif act == "key":
                        await sess.press_key(str(msg.get("key") or ""), modifiers=int(msg.get("modifiers") or 0))
                    elif act == "resize":
                        w = msg.get("width")
                        h = msg.get("height")
                        if isinstance(w, (int, float)) and isinstance(h, (int, float)) and w >= 200 and h >= 200:
                            await sess.set_viewport(int(w), int(h))
                            await _ws_send_meta()
                    elif act == "open":
                        url = str(msg.get("url") or "").strip()
                        w = msg.get("width")
                        h = msg.get("height")
                        if isinstance(w, (int, float)) and isinstance(h, (int, float)) and w >= 200 and h >= 200:
                            await sess.set_viewport(int(w), int(h))
                        if url:
                            await sess.open(url)
                            await sess.start_screencast(quality=60, every_nth_frame=1)
                            await sess.refresh_meta()
                            await _ws_send_meta()
                    elif act == "back":
                        await sess.eval_js("history.back()")
                    elif act == "forward":
                        await sess.eval_js("history.forward()")
                    elif act == "reload":
                        await sess.eval_js("location.reload()")
                    elif act == "close":
                        await sess.close()
                        await _ws_send_meta()
                    elif act == "meta":
                        if sess.active:
                            await sess.refresh_meta()
                        await _ws_send_meta()
            except (asyncio.IncompleteReadError, ConnectionResetError, BrokenPipeError, asyncio.CancelledError, OSError):
                pass
            finally:
                stop_ev.set()

        t_frames = asyncio.create_task(_pump_frames())
        t_inputs = asyncio.create_task(_pump_inputs())
        try:
            await asyncio.gather(t_frames, t_inputs, return_exceptions=True)
        finally:
            stop_ev.set()
            t_frames.cancel()
            t_inputs.cancel()
        return True

    if method == "GET" and path == "/browser/stream":
        sess = get_shared_browser_session(server.runtime._workspace_root)
        if not sess.active:
            await server._send_json(writer, "404 Not Found", {"error": "Browser is not active"})
            return True
        await sess.start_screencast(quality=60, every_nth_frame=1)
        if not sess.last_frame_bytes:
            await sess.capture_live_frame()

        hdrs = (
            "HTTP/1.1 200 OK\r\n"
            "Content-Type: multipart/x-mixed-replace; boundary=mhframe\r\n"
            "Cache-Control: no-store, no-cache, must-revalidate\r\n"
            "Pragma: no-cache\r\n"
            "Connection: close\r\n\r\n"
        ).encode("ascii")
        writer.write(hdrs)
        await writer.drain()

        seq = 0
        try:
            if sess.last_frame_bytes:
                frame = sess.last_frame_bytes
                seq = sess._frame_seq
                part = (
                    f"--mhframe\r\nContent-Type: image/jpeg\r\nContent-Length: {len(frame)}\r\n\r\n"
                ).encode("ascii") + frame + b"\r\n"
                writer.write(part)
                await writer.drain()
            while sess.active:
                next_seq, frame = await sess.wait_next_frame(seq, timeout=5.0)
                if not sess.active:
                    break
                if next_seq > seq and frame:
                    seq = next_seq
                    part = (
                        f"--mhframe\r\nContent-Type: image/jpeg\r\nContent-Length: {len(frame)}\r\n\r\n"
                    ).encode("ascii") + frame + b"\r\n"
                    writer.write(part)
                    await writer.drain()
        except (ConnectionResetError, BrokenPipeError, asyncio.CancelledError, OSError):
            pass
        return True

    if method == "GET" and path == "/browser/state":
        sess = get_shared_browser_session(server.runtime._workspace_root)
        refresh = query.get("refresh", ["0"])[0] == "1"
        meta_only = query.get("meta", ["0"])[0] == "1"
        if meta_only:
            state = await sess.refresh_meta() if sess.active else sess.state_dict(include_frame=False)
        elif refresh and sess.active:
            state = await sess.capture_live_frame()
        else:
            state = sess.state_dict(include_frame=not sess._screencast_active)
        await server._send_json(writer, "200 OK", state)
        return True

    if method == "POST" and path == "/browser/action":
        sess = get_shared_browser_session(server.runtime._workspace_root)
        payload = json.loads(body.decode("utf-8")) if body else {}
        act = str(payload.get("action") or "").strip().lower()
        url = str(payload.get("url") or "").strip()
        w = payload.get("width")
        h = payload.get("height")
        try:
            if isinstance(w, (int, float)) and isinstance(h, (int, float)) and w >= 200 and h >= 200:
                await sess.set_viewport(int(w), int(h))

            if act == "click":
                await sess.click_at(
                    float(payload.get("x") or 0),
                    float(payload.get("y") or 0),
                    button=str(payload.get("button") or "left"),
                    click_count=int(payload.get("click_count") or 1),
                )
                await server._send_json(writer, "200 OK", sess.state_dict(include_frame=False))
                return True
            if act == "scroll":
                await sess.scroll_at(
                    float(payload.get("x") or sess.viewport_width / 2),
                    float(payload.get("y") or sess.viewport_height / 2),
                    float(payload.get("delta_x") or 0),
                    float(payload.get("delta_y") or 0),
                )
                await server._send_json(writer, "200 OK", sess.state_dict(include_frame=False))
                return True
            if act == "type":
                await sess.type_text(str(payload.get("text") or ""))
                await server._send_json(writer, "200 OK", sess.state_dict(include_frame=False))
                return True
            if act == "key":
                await sess.press_key(str(payload.get("key") or ""))
                await server._send_json(writer, "200 OK", sess.state_dict(include_frame=False))
                return True

            if act == "open" and url:
                await sess.open(url)
                await sess.start_screencast(quality=60, every_nth_frame=1)
            elif act == "resize":
                if sess.active:
                    await sess.start_screencast(quality=60, every_nth_frame=1)
            elif act == "back":
                await sess.eval_js("history.back()")
            elif act == "forward":
                await sess.eval_js("history.forward()")
            elif act == "reload":
                await sess.eval_js("location.reload()")
            elif act == "close":
                await sess.close()
                await server._send_json(writer, "200 OK", sess.state_dict(include_frame=False))
                return True

            if sess.active and not sess._screencast_active:
                await sess.start_screencast(quality=60, every_nth_frame=1)
            state = await sess.refresh_meta() if sess._screencast_active else await sess.capture_live_frame()
            await server._send_json(writer, "200 OK", state)
        except Exception as exc:
            await server._send_json(writer, "400 Bad Request", {"error": str(exc)})
        return True

    return False
