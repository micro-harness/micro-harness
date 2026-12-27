# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/services/lsp_feedback.py - Passive LSP diagnostic registry and <system-reminder> formatter.

"""Passive LSP diagnostic tracking that surfaces new errors/warnings after file edits."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
from urllib.parse import unquote, urlparse

_SEVERITY_MAP: dict[int, str] = {
    1: "Error",
    2: "Warning",
    3: "Info",
    4: "Hint",
}


@dataclass(frozen=True, slots=True)
class DiagnosticEntry:
    message: str
    severity: str
    line: int
    character: int
    source: str = ""
    code: str = ""


@dataclass(slots=True)
class DiagnosticFile:
    uri: str
    diagnostics: list[DiagnosticEntry] = field(default_factory=list)


def _uri_to_path(uri: str) -> str:
    if uri.startswith("file://"):
        parsed = urlparse(uri)
        p = unquote(parsed.path)
        if len(p) >= 3 and p[0] == "/" and p[2] == ":":
            p = p[1:]
        return p
    return uri


def format_diagnostics_for_attachment(params: dict[str, Any]) -> DiagnosticFile:
    """Normalize an LSP `textDocument/publishDiagnostics` notification payload."""
    uri = _uri_to_path(str(params.get("uri") or ""))
    entries: list[DiagnosticEntry] = []
    for raw in params.get("diagnostics") or []:
        if not isinstance(raw, dict):
            continue
        sev = _SEVERITY_MAP.get(int(raw.get("severity") or 1), "Error")
        rng = raw.get("range") or {}
        start = rng.get("start") or {}
        code_raw = raw.get("code")
        entries.append(
            DiagnosticEntry(
                message=str(raw.get("message") or ""),
                severity=sev,
                line=int(start.get("line", 0)) + 1,
                character=int(start.get("character", 0)) + 1,
                source=str(raw.get("source") or ""),
                code="" if code_raw is None else str(code_raw),
            )
        )
    return DiagnosticFile(uri=uri, diagnostics=entries)


class LSPDiagnosticRegistry:
    """Stores pending LSP diagnostics and drains only unseen/changed items for prompt feedback."""

    def __init__(self) -> None:
        self._pending: dict[str, DiagnosticFile] = {}
        self._delivered_sig: dict[str, tuple[tuple[str, int, str], ...]] = {}

    def publish(self, params: dict[str, Any]) -> DiagnosticFile:
        df = format_diagnostics_for_attachment(params)
        sig = tuple((d.severity, d.line, d.message) for d in df.diagnostics)
        if not df.diagnostics:
            self._pending.pop(df.uri, None)
            self._delivered_sig.pop(df.uri, None)
            return df
        if self._delivered_sig.get(df.uri) != sig:
            self._pending[df.uri] = df
        return df

    def drain_reminder(self, *, max_items: int = 20) -> str:
        """Consume pending diagnostics and return a `<system-reminder>` block (or empty string)."""
        if not self._pending:
            return ""
        lines: list[str] = ["<system-reminder>", "# Passive LSP Diagnostics"]
        count = 0
        for uri, df in list(self._pending.items()):
            self._delivered_sig[uri] = tuple((d.severity, d.line, d.message) for d in df.diagnostics)
            for d in df.diagnostics:
                if count >= max_items:
                    break
                tag = f"{d.source}({d.code})" if d.source and d.code else (d.source or d.code)
                suffix = f" [{tag}]" if tag else ""
                lines.append(f"- {uri}:{d.line}:{d.character} [{d.severity}] {d.message}{suffix}")
                count += 1
        self._pending.clear()
        if count == 0:
            return ""
        lines.append("</system-reminder>")
        return "\n".join(lines)
