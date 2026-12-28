# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/tools/lsp.py - Zero-dependency stdio JSON-RPC LSP client.

"""Zero-dependency stdio JSON-RPC LSP client for definition, references, hover, and symbols."""

from __future__ import annotations

import json
import pathlib
import shutil
import subprocess
from typing import Any

from ..base import ToolSpec


def _find_lsp_server(ext: str) -> list[str] | None:
    ext_l = ext.lower()
    if ext_l in (".py", ".pyi"):
        for bin_name in ("pyright-langserver", "pylsp"):
            found = shutil.which(bin_name)
            if found:
                return [found, "--stdio"] if "pyright" in bin_name else [found]
    elif ext_l in (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs"):
        found = shutil.which("typescript-language-server")
        if found:
            return [found, "--stdio"]
    return None


def _encode_rpc(payload: dict[str, Any]) -> bytes:
    raw = json.dumps(payload).encode("utf-8")
    return f"Content-Length: {len(raw)}\r\n\r\n".encode("ascii") + raw


def _read_rpc(stream: Any) -> dict[str, Any] | None:
    headers: dict[str, str] = {}
    while True:
        line = stream.readline()
        if not line:
            return None
        s = line.decode("ascii", errors="replace").strip()
        if not s:
            break
        if ":" in s:
            k, v = s.split(":", 1)
            headers[k.strip().lower()] = v.strip()
    length = int(headers.get("content-length", "0") or "0")
    if length <= 0:
        return None
    body = stream.read(length)
    return json.loads(body.decode("utf-8", errors="replace"))


def make_lsp_tools(workspace_root: pathlib.Path) -> tuple[ToolSpec, ...]:
    """Expose `lsp` tool (definition, references, hover, documentSymbol) with zero runtime deps."""
    root = workspace_root.resolve()

    def lsp(
        operation: str,
        file_path: str,
        line: int = 1,
        character: int = 1,
    ) -> str:
        """Query an installed language server (pyright / typescript-language-server) over stdio."""
        op_map = {
            "definition": "textDocument/definition",
            "references": "textDocument/references",
            "hover": "textDocument/hover",
            "documentsymbol": "textDocument/documentSymbol",
        }
        method = op_map.get((operation or "").strip().lower())
        if method is None:
            return f"ERROR: unsupported operation {operation!r}; use definition|references|hover|documentSymbol."

        cand = pathlib.Path(file_path)
        fpath = cand.resolve() if cand.is_absolute() else (root / cand).resolve()
        if not fpath.is_file():
            return f"ERROR: file not found: {file_path}"

        cmd = _find_lsp_server(fpath.suffix)
        if cmd is None:
            return f"No LSP server found on PATH for {fpath.suffix or 'file'} (install pyright-langserver or typescript-language-server)."

        uri = fpath.as_uri()
        root_uri = root.as_uri()
        text = fpath.read_text(encoding="utf-8", errors="replace")
        lang_id = "python" if fpath.suffix in (".py", ".pyi") else "typescript"

        from ...core.subproc import win_no_window_kwargs

        proc = subprocess.Popen(
            cmd,
            cwd=str(root),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            **win_no_window_kwargs(),
        )
        try:
            assert proc.stdin is not None and proc.stdout is not None
            proc.stdin.write(_encode_rpc({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"processId": None, "rootUri": root_uri, "capabilities": {}}}))
            proc.stdin.flush()
            while True:
                msg = _read_rpc(proc.stdout)
                if msg is None or msg.get("id") == 1:
                    break
            proc.stdin.write(_encode_rpc({"jsonrpc": "2.0", "method": "initialized", "params": {}}))
            proc.stdin.write(_encode_rpc({"jsonrpc": "2.0", "method": "textDocument/didOpen", "params": {"textDocument": {"uri": uri, "languageId": lang_id, "version": 1, "text": text}}}))
            params: dict[str, Any] = {"textDocument": {"uri": uri}}
            if method != "textDocument/documentSymbol":
                params["position"] = {"line": max(0, int(line) - 1), "character": max(0, int(character) - 1)}
            if method == "textDocument/references":
                params["context"] = {"includeDeclaration": True}
            proc.stdin.write(_encode_rpc({"jsonrpc": "2.0", "id": 2, "method": method, "params": params}))
            proc.stdin.flush()
            result_msg: dict[str, Any] | None = None
            for _ in range(30):
                msg = _read_rpc(proc.stdout)
                if msg is None:
                    break
                if msg.get("id") == 2:
                    result_msg = msg
                    break
            return json.dumps(result_msg.get("result") if result_msg else None, indent=2)[:4000]
        finally:
            try:
                proc.terminate()
                proc.wait(timeout=1.5)
            except Exception:
                proc.kill()

    return (
        ToolSpec(
            name="lsp",
            fn=lsp,
            description="Query installed language server (definition, references, hover, documentSymbol) over stdio.",
            parameters={
                "type": "object",
                "properties": {
                    "operation": {"type": "string", "enum": ["definition", "references", "hover", "documentSymbol"]},
                    "file_path": {"type": "string"},
                    "line": {"type": "integer", "description": "1-based line number."},
                    "character": {"type": "integer", "description": "1-based column number."},
                },
                "required": ["operation", "file_path"],
            },
            access="read",
            defer_loading=True,
        ),
    )
