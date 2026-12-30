# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/tools/FileReadTool/tool.py - FileReadTool (`read_file`, `read_files`, `code_outline`).

"""File reading and structural outline tools (`read_file`, `read_files`, `code_outline`)."""

from __future__ import annotations

import ast
import base64
import json
import pathlib
import re
from typing import Any

from ..base import ToolSpec
from ..shared.fs_helpers import FileReadTracker, _resolve

_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
_MAX_IMAGE_READ_BYTES = 20 * 1024 * 1024
_VIDEO_EXTS = {
    ".mp4": "video/mp4",
    ".webm": "video/webm",
    ".mov": "video/quicktime",
    ".mkv": "video/x-matroska",
}
_MAX_VIDEO_READ_BYTES = 25 * 1024 * 1024


def make_file_read_tools(
    workspace_root: pathlib.Path,
    *,
    tracker: FileReadTracker | None = None,
) -> tuple[ToolSpec, ...]:
    root = workspace_root.resolve()
    read_tracker = tracker if tracker is not None else FileReadTracker()

    _MAX_UNBOUNDED_READ_BYTES = 256 * 1024  # 256KB full-file read guard

    def read_file(
        path: str,
        start_line: int = 1,
        end_line: int = 2000,
        offset: int | None = None,
        limit: int | None = None,
    ) -> str | dict[str, Any]:
        """Read a UTF-8 text file (with 1-indexed line numbers), an image file, or a video file (`.mp4`, `.webm`, `.mov`, `.mkv`)."""
        target = _resolve(root, path)
        if not target.is_file():
            raise FileNotFoundError(f"File not found: {path}")
        read_tracker.record(target)
        try:
            fsize = target.stat().st_size
        except OSError:
            fsize = 0
        if target.suffix.lower() in _IMAGE_EXTS:
            if fsize > _MAX_IMAGE_READ_BYTES:
                mb = fsize / (1024 * 1024)
                return f"ERROR: Image file ({mb:.1f}MB) exceeds maximum allowed size (20MB): {path}"
            raw_bytes = target.read_bytes()
            if len(raw_bytes) == 0:
                return f"File exists but has empty contents: {path}"
            from ...perception.mirage import detect_image_info

            info = detect_image_info(raw_bytes)
            mime = str(info.get("mime_type") or "image/png")
            b64 = base64.b64encode(raw_bytes).decode("ascii")
            data_url = f"data:{mime};base64,{b64}"
            dims = f" {info['width']}x{info['height']}" if info.get("width") and info.get("height") else ""
            return {
                "content": f"Loaded image {path} ({info.get('format', 'image')}{dims}, {len(raw_bytes):,} bytes).",
                "images": [data_url],
            }
        if target.suffix.lower() in _VIDEO_EXTS:
            if fsize > _MAX_VIDEO_READ_BYTES:
                mb = fsize / (1024 * 1024)
                return f"ERROR: Video file ({mb:.1f}MB) exceeds maximum allowed size (25MB): {path}"
            raw_bytes = target.read_bytes()
            if len(raw_bytes) == 0:
                return f"File exists but has empty contents: {path}"
            ext = target.suffix.lower()
            mime = _VIDEO_EXTS[ext]
            b64 = base64.b64encode(raw_bytes).decode("ascii")
            data_url = f"data:{mime};base64,{b64}"
            return {
                "content": f"Loaded video {path} ({ext[1:]}, {len(raw_bytes):,} bytes).",
                "videos": [data_url],
            }
        explicit_slice = (offset is not None) or (limit is not None) or (start_line != 1) or (end_line != 2000)
        if fsize > _MAX_UNBOUNDED_READ_BYTES and not explicit_slice:
            mb = fsize / (1024 * 1024)
            size_label = f"{mb:.1f}MB" if mb >= 1.0 else f"{fsize // 1024}KB"
            return (
                f"ERROR: File content ({size_label}) exceeds maximum allowed size (256KB). "
                "Use offset and limit (or start_line/end_line) parameters to read specific portions of the file, "
                "or use grep_text to search for specific content instead of reading the whole file."
            )
        raw_bytes = target.read_bytes()
        if len(raw_bytes) == 0:
            return f"File exists but has empty contents: {path}"
        if b"\x00" in raw_bytes[:8192]:
            return f"Binary file ({len(raw_bytes):,} bytes): {path}. Use a specialized tool or shell command to inspect binary data."
        lines = raw_bytes.decode("utf-8", errors="replace").splitlines()
        total = len(lines)
        eff_start = max(1, int(offset) if offset is not None else int(start_line))
        eff_end = (eff_start + max(1, int(limit)) - 1) if limit is not None else int(end_line)
        s = eff_start - 1
        e = min(total, max(s + 1, eff_end))
        body = "\n".join(f"{i + 1}: {lines[i]}" for i in range(s, e))
        if e < total:
            body += f"\n[Showing lines {eff_start}-{e} of {total}. Use start_line/end_line or offset/limit to read more.]"
        return body

    def read_files(paths: list[str], start_line: int = 1, end_line: int = 2000) -> str:
        """Read multiple UTF-8 text files in one batched call."""
        if isinstance(paths, str):
            raw_s = paths.strip()
            try:
                parsed = json.loads(raw_s)
                paths = [str(p) for p in parsed] if isinstance(parsed, list) else [raw_s]
            except Exception:
                paths = [p.strip() for p in raw_s.splitlines() if p.strip()]
        chunks: list[str] = []
        for raw in paths[:12]:
            try:
                body = read_file(raw, start_line=start_line, end_line=end_line)
                chunks.append(f"=== {raw} ===\n{body}")
            except Exception as exc:
                chunks.append(f"=== {raw} ===\nERROR: {exc}")
        return "\n\n".join(chunks)

    async def code_outline(path: str, symbol: str = "") -> str:
        """Return classes, functions, and line ranges for a source file in <10ms."""
        target = _resolve(root, path)
        if not target.is_file():
            return f"Error: file not found: {path}"
        text = target.read_text(encoding="utf-8", errors="replace")
        needle = symbol.strip().lower()
        entries: list[str] = []
        suffix = target.suffix.lower()

        if suffix == ".py":
            try:
                tree = ast.parse(text)
            except SyntaxError as exc:
                return f"SyntaxError: {exc.msg} (line {exc.lineno})"

            def _visit(node: ast.AST, prefix: str = "") -> None:
                for child in ast.iter_child_nodes(node):
                    if isinstance(child, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                        kind = (
                            "class"
                            if isinstance(child, ast.ClassDef)
                            else ("async def" if isinstance(child, ast.AsyncFunctionDef) else "def")
                        )
                        qname = f"{prefix}.{child.name}" if prefix else child.name
                        end_ln = getattr(child, "end_lineno", child.lineno)
                        if not needle or needle in qname.lower():
                            entries.append(f"L{child.lineno}-{end_ln} {kind} {qname}")
                        if isinstance(child, ast.ClassDef):
                            _visit(child, qname)

            _visit(tree)
        else:
            sym_re = re.compile(
                r"^\s*(?:export\s+(?:default\s+)?)?"
                r"(?:async\s+)?(function|class|interface|type|const|let|func|fn|struct|impl|enum)\s+"
                r"([A-Za-z_][A-Za-z0-9_]*)"
            )
            for idx, line in enumerate(text.splitlines(), 1):
                m = sym_re.match(line)
                if m:
                    kind, name = m.group(1), m.group(2)
                    if not needle or needle in name.lower():
                        entries.append(f"L{idx} {kind} {name}")

        if not entries:
            return "(no symbols matched)" if needle else "(no top-level symbols found)"
        return "\n".join(entries[:200])

    def _schema(props: dict[str, Any], req: list[str]) -> dict[str, Any]:
        return {"type": "object", "properties": props, "required": req}

    return (
        ToolSpec(
            name="read_file",
            fn=read_file,
            description=(
                "Reads a file from the local filesystem.\n\n"
                "- When you already know which part of the file you need, only read that part with `start_line` and `end_line`.\n"
                "- Results are returned with line numbers starting at 1.\n"
                "- Do NOT re-read a file you just edited to verify — `edit_file`/`write_file` would have errored if the change failed."
            ),
            parameters=_schema(
                {
                    "path": {"type": "string"},
                    "start_line": {"type": "integer"},
                    "end_line": {"type": "integer"},
                    "offset": {"type": "integer", "description": "1-indexed start line alias."},
                    "limit": {"type": "integer", "description": "Number of lines to read."},
                },
                ["path"],
            ),
            access="read",
        ),
        ToolSpec(
            name="read_files",
            fn=read_files,
            description="Batch-read multiple UTF-8 files in one call.",
            parameters=_schema(
                {
                    "paths": {"type": "array", "items": {"type": "string"}},
                    "start_line": {"type": "integer"},
                    "end_line": {"type": "integer"},
                },
                ["paths"],
            ),
            access="read",
        ),
        ToolSpec(
            name="code_outline",
            fn=code_outline,
            description="List classes, functions, and line ranges for a file so you can read exact slices.",
            parameters=_schema({"path": {"type": "string"}, "symbol": {"type": "string"}}, ["path"]),
            access="read",
        ),
    )
