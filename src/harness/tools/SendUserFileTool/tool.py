# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/tools/SendUserFileTool/tool.py - SendUserFileTool (`send_user_file`).

"""Deliver a verified workspace file/artifact to the user UI via durable `ui.file` SSE events."""

from __future__ import annotations

import json
import mimetypes
import pathlib
import uuid
from typing import Any

from ...core.types import StreamEvent
from ..base import ToolSpec
from ..shared.state import _IMAGE_EXTS


def make_send_user_file_tool(
    workspace_root: pathlib.Path,
    *,
    runtime: Any = None,
    session_id: str = "default",
) -> ToolSpec:
    root = workspace_root.resolve()

    async def send_user_file(file_path: str, caption: str = "") -> str:
        """Validate an existing file and emit a `ui.file` event delivering it cleanly to the user."""
        cand = pathlib.Path(file_path)
        fpath = cand.resolve() if cand.is_absolute() else (root / cand).resolve()
        if not fpath.is_file():
            return json.dumps({"delivered": False, "error": f"File not found: {file_path}"})
        mime, _ = mimetypes.guess_type(str(fpath))
        payload = {
            "delivered": True,
            "path": str(fpath),
            "name": fpath.name,
            "size": fpath.stat().st_size,
            "mime_type": mime or "application/octet-stream",
            "isImage": fpath.suffix.lower() in _IMAGE_EXTS,
            "caption": (caption or "").strip(),
        }
        if runtime is not None and getattr(runtime, "event_bus", None) is not None:
            await runtime.event_bus.emit(
                StreamEvent(
                    type="ui.file",
                    run_id=f"file_{uuid.uuid4().hex[:8]}",
                    agent_id="files",
                    session_id=session_id,
                    data=payload,
                    durable=True,
                )
            )
        return json.dumps(payload)

    return ToolSpec(
        name="send_user_file",
        fn=send_user_file,
        description="Deliver a generated or existing workspace file directly to the user with metadata and optional caption.",
        parameters={
            "type": "object",
            "properties": {
                "file_path": {"type": "string", "description": "Path to the file to deliver."},
                "caption": {"type": "string", "description": "Optional short description of the file."},
            },
            "required": ["file_path"],
        },
        access="read",
        defer_loading=True,
    )
