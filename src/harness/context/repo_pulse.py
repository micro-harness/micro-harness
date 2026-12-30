# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/context/repo_pulse.py - Zero-roundtrip Turn-1 workspace snapshot & test-runner detector.

"""Zero-roundtrip Turn-1 workspace snapshot (`repo_pulse`).

Eliminates initial `glob_files` + `read_file` discovery steps by providing a
compact workspace map (and inlining small workspaces <= 6 files / 12 KB) plus
auto-detected verification commands before Step 1 calls the LLM.
"""

from __future__ import annotations

import os
import pathlib
import re

from ..core.paths import IGNORED_DATA_DIRS

_SKIP_DIRS = {
    ".git",
    "__pycache__",
    "node_modules",
    ".venv",
    "venv",
    ".pytest_cache",
    "dist",
    "build",
    "jobs",
    *IGNORED_DATA_DIRS,
}
_TEXT_EXTS = {
    ".py", ".ts", ".tsx", ".js", ".jsx", ".json", ".yaml", ".yml",
    ".toml", ".md", ".txt", ".sh", ".scm", ".c", ".h", ".rs", ".go",
}
_SYM_RE = re.compile(r"^(?:async\s+)?(?:def|class)\s+[A-Za-z_][A-Za-z0-9_]*")


def _detect_test_cmd(root: pathlib.Path, rel_files: list[str]) -> str:
    if any(f.endswith(".py") and ("test_" in f or "_test.py" in f) for f in rel_files):
        return "PYTHONPATH=src python -m pytest -q" if (root / "src").is_dir() else "python -m pytest -q"
    if (root / "package.json").is_file():
        return "npm test"
    if (root / "Cargo.toml").is_file():
        return "cargo test"
    if (root / "Makefile").is_file():
        return "make test"
    return ""


def build_repo_pulse(workspace_root: pathlib.Path, *, max_files: int = 40) -> str:
    """Build a compact `<repo_pulse>` block for Turn 1."""
    root = workspace_root.resolve()
    if not root.is_dir():
        return ""

    files: list[tuple[str, pathlib.Path, int]] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in _SKIP_DIRS)
        base = pathlib.Path(dirpath)
        for fname in sorted(filenames):
            fpath = base / fname
            try:
                size = fpath.stat().st_size
            except OSError:
                continue
            rel = fpath.relative_to(root).as_posix()
            files.append((rel, fpath, size))
            if len(files) >= max_files:
                break
        if len(files) >= max_files:
            break

    if not files:
        return ""

    rel_list = [r for r, _, _ in files]
    test_cmd = _detect_test_cmd(root, rel_list)
    total_text_bytes = sum(sz for r, fp, sz in files if fp.suffix.lower() in _TEXT_EXTS and sz <= 8192)

    out: list[str] = [f"<repo_pulse root=\"{root}\">"]
    if test_cmd:
        out.append(f"verify_cmd: {test_cmd}")

    # Small workspace fast-path: inline numbered contents so Turn 1 needs 0 read calls
    inline_candidates = [(r, fp, sz) for r, fp, sz in files if fp.suffix.lower() in _TEXT_EXTS and sz <= 8192]
    if len(files) <= 6 and inline_candidates and total_text_bytes <= 12_000:
        out.append(f"files ({len(files)}):")
        for r, fp, _ in inline_candidates:
            try:
                lines = fp.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                continue
            out.append(f"--- {r} ({len(lines)} lines) ---")
            for idx, line in enumerate(lines[:120], 1):
                out.append(f"{idx}: {line}")
            if len(lines) > 120:
                out.append(f"... [{len(lines) - 120} more lines]")
        out.append("</repo_pulse>")
        return "\n".join(out)

    # Larger repo: compact file list + top-level symbols
    out.append(f"files ({len(files)}{'+' if len(files) >= max_files else ''}):")
    for r, fp, sz in files[:30]:
        line_info = f"{sz}B"
        syms: list[str] = []
        if fp.suffix.lower() == ".py" and sz <= 120_000:
            try:
                text_lines = fp.read_text(encoding="utf-8", errors="replace").splitlines()
                line_info = f"{len(text_lines)}L"
                for tl in text_lines:
                    m = _SYM_RE.match(tl)
                    if m:
                        syms.append(m.group(0).split()[-1])
                        if len(syms) >= 6:
                            break
            except OSError:
                pass
        sym_str = f" [{', '.join(syms)}]" if syms else ""
        out.append(f"- {r} ({line_info}){sym_str}")
    out.append("</repo_pulse>")
    return "\n".join(out)
