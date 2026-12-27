# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/tools/REPLTool/tool.py - Persistent stateful per-session Python REPL (`repl_eval`, `repl_reset`).

"""Persistent per-session Python REPL (`repl_eval`, `repl_reset`) with stdout/stderr capture."""

from __future__ import annotations

import contextlib
import io
import json
import pathlib
import traceback
from typing import Any

from ..base import ToolSpec

_REPL_NAMESPACES: dict[str, dict[str, Any]] = {}


def make_repl_tools(
    workspace_root: pathlib.Path,
    *,
    session_id: str = "default",
) -> tuple[ToolSpec, ...]:
    root = workspace_root.resolve()
    key = f"{session_id}::{root}"

    def _get_ns() -> dict[str, Any]:
        ns = _REPL_NAMESPACES.get(key)
        if ns is None:
            ns = {"__name__": "__repl__", "WORKSPACE": str(root)}
            _REPL_NAMESPACES[key] = ns
        return ns

    def repl_eval(code: str, reset: bool = False) -> str:
        """Execute Python code in a persistent per-session namespace and return captured stdout/result."""
        if reset:
            _REPL_NAMESPACES.pop(key, None)
        ns = _get_ns()
        buf_out = io.StringIO()
        buf_err = io.StringIO()
        value_repr = ""
        error_text = ""
        src = (code or "").strip()
        if not src:
            return json.dumps({"ok": True, "stdout": "", "result": ""})
        try:
            with contextlib.redirect_stdout(buf_out), contextlib.redirect_stderr(buf_err):
                try:
                    compiled = compile(src, "<repl>", "eval")
                    val = eval(compiled, ns, ns)
                    if val is not None:
                        value_repr = repr(val)[:4000]
                except SyntaxError:
                    compiled = compile(src, "<repl>", "exec")
                    exec(compiled, ns, ns)
        except Exception:
            error_text = traceback.format_exc()[-2000:]
        return json.dumps({
            "ok": not bool(error_text),
            "stdout": buf_out.getvalue()[:8000],
            "stderr": buf_err.getvalue()[:4000],
            "result": value_repr,
            "error": error_text,
            "vars": sorted(k for k in ns.keys() if not k.startswith("_"))[:40],
        })

    def repl_reset() -> str:
        """Clear all variables and state in this session's persistent REPL namespace."""
        _REPL_NAMESPACES.pop(key, None)
        return json.dumps({"ok": True, "reset": True})

    return (
        ToolSpec(
            name="repl_eval",
            fn=repl_eval,
            description="Execute Python in a persistent per-session REPL (variables persist across calls). Set `reset=true` to clear state.",
            parameters={
                "type": "object",
                "properties": {
                    "code": {"type": "string", "description": "Python snippet or expression to execute."},
                    "reset": {"type": "boolean", "description": "Reset REPL state before running."},
                },
                "required": ["code"],
            },
            access="exec",
            defer_loading=True,
            is_concurrency_safe=False,
        ),
        ToolSpec(
            name="repl_reset",
            fn=repl_reset,
            description="Clear the persistent per-session Python REPL namespace.",
            parameters={"type": "object", "properties": {}, "required": []},
            access="exec",
            defer_loading=True,
        ),
    )
