# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/streaming/protocol.py - SSE wire protocol encoder/decoder (zero dependencies).

"""SSE wire protocol encoder/decoder (zero dependencies)."""

from __future__ import annotations

import json
from typing import Any

from ..core.types import StreamEvent


def encode_sse(event: StreamEvent) -> bytes:
    """Format a StreamEvent as a standard UTF-8 `text/event-stream` frame."""
    payload = json.dumps(event.to_dict(), separators=(",", ":"))
    frame = f"id: {event.seq}\nevent: {event.type}\ndata: {payload}\n\n"
    return frame.encode("utf-8")


def encode_comment(text: str = "ping") -> bytes:
    return f": {text}\n\n".encode("utf-8")


def parse_sse_block(block: str) -> dict[str, Any] | None:
    """Parse a single SSE text block into `{id, event, data}` (useful for TUI clients/tests)."""
    ev_id: int | None = None
    ev_name = "message"
    data_lines: list[str] = []
    for line in block.splitlines():
        if not line or line.startswith(":"):
            continue
        if line.startswith("id:"):
            raw_id = line[3:].strip()
            if raw_id.isdigit():
                ev_id = int(raw_id)
        elif line.startswith("event:"):
            ev_name = line[6:].strip()
        elif line.startswith("data:"):
            data_lines.append(line[5:].lstrip())
    if not data_lines:
        return None
    raw_data = "\n".join(data_lines)
    try:
        parsed = json.loads(raw_data)
    except json.JSONDecodeError:
        parsed = raw_data
    return {"id": ev_id, "event": ev_name, "data": parsed}
