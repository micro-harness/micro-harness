# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/tools/BriefTool/tool.py - BriefTool (`brief_user`).

"""User-facing progress brief tool (`brief_user`) with validated attachments and live `ui.brief` events."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import pathlib
import uuid
from typing import Any

from ...core.types import StreamEvent
from ..base import ToolSpec
from ..shared.state import _IMAGE_EXTS


def make_brief_tool(
    workspace_root: pathlib.Path,
    *,
    runtime: Any = None,
    session_id: str = "default",
) -> ToolSpec:
    root = workspace_root.resolve()

    async def brief_user(
        message: str,
        attachments: list[str] | None = None,
        status: str = "normal",
    ) -> str:
        """Send a concise user-facing brief with resolved attachment metadata and live `ui.brief` event."""
        resolved: list[dict[str, Any]] = []
        for raw_p in attachments or []:
            cand = pathlib.Path(raw_p)
            fpath = cand.resolve() if cand.is_absolute() else (root / cand).resolve()
            if not fpath.is_file():
                return json.dumps({"briefed": False, "error": f"Attachment not found: {raw_p}"})
            resolved.append({
                "path": str(fpath),
                "size": fpath.stat().st_size,
                "isImage": fpath.suffix.lower() in _IMAGE_EXTS,
            })
        sent_at = datetime.now(timezone.utc).isoformat()
        payload = {
            "briefed": True,
            "message": message,
            "status": status if status in ("normal", "proactive") else "normal",
            "attachments": resolved,
            "sentAt": sent_at,
        }
        if runtime is not None and getattr(runtime, "event_bus", None) is not None:
            await runtime.event_bus.emit(
                StreamEvent(
                    type="ui.brief",
                    run_id=f"brief_{uuid.uuid4().hex[:8]}",
                    agent_id="brief",
                    session_id=session_id,
                    data=payload,
                    durable=True,
                )
            )
        return json.dumps(payload)

    return ToolSpec(
        name="brief_user",
        fn=brief_user,
        description="Send a concise user-facing progress brief with optional file path attachments and status (`normal` | `proactive`).",
        parameters={
            "type": "object",
            "properties": {
                "message": {"type": "string"},
                "attachments": {"type": "array", "items": {"type": "string"}},
                "status": {"type": "string", "enum": ["normal", "proactive"]},
            },
            "required": ["message"],
        },
        access="read",
        defer_loading=True,
    )
