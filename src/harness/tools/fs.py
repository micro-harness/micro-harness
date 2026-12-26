# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/tools/fs.py - Built-in coding filesystem tools with Codex-style 4-pass fuzzy edit, inline syntax check, batch ops, and verify_cmd fusion.

"""Built-in coding filesystem tools governed by PermissionPolicy.

Provides:
- `read_file`   (access="read", line-ranged, bounded output)
- `read_files`  (access="read", batched multi-file read in 1 tool call)
- `write_file`  (access="write", inline syntax check + optional verify_cmd)
- `edit_file`   (access="write", 4-pass fuzzy sequence match, fuzzy miss hints, inline syntax check + optional verify_cmd)
- `multi_edit`  (access="write", batched multi-file edits + optional verify_cmd)
- `glob_files`  (access="read", junk-skipping capped file listing)
- `grep_text`   (access="read", regex search with optional context_lines)
"""

from __future__ import annotations

import ast
import difflib
import fnmatch
import json
import os
import pathlib
import re
import shutil
import subprocess
from typing import Any

from .base import ToolSpec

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
    ".micro_harness_data",
}

_PUNCT_TRANS = str.maketrans(
    {
        "\u2010": "-",
        "\u2011": "-",
        "\u2012": "-",
        "\u2013": "-",
        "\u2014": "-",
        "\u2015": "-",
        "\u2212": "-",
        "\u2018": "'",
        "\u2019": "'",
        "\u201a": "'",
        "\u201b": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u201e": '"',
        "\u201f": '"',
        "\u00a0": " ",
        "\u2002": " ",
        "\u2003": " ",
        "\u2009": " ",
        "\u202f": " ",
        "\u3000": " ",
    }
)


def _normalize_msys_path(raw_path: str) -> str:
    """Convert Git Bash / MSYS paths like `/c/Users/...` to `C:\\Users\\...` on Windows."""
    if os.name == "nt" and raw_path:
        m = re.match(r"^/([a-zA-Z])(?:/(.*))?$", raw_path.strip())
        if m:
            drive = m.group(1).upper()
            rest = (m.group(2) or "").replace("/", "\\")
            return f"{drive}:\\{rest}"
    return raw_path


def _resolve(root: pathlib.Path, raw_path: str) -> pathlib.Path:
    p = pathlib.Path(_normalize_msys_path(raw_path))
    return p.resolve() if p.is_absolute() else (root / p).resolve()


def _seek_line_sequence(lines: list[str], pattern: list[str]) -> tuple[int, int] | None:
    """Codex-inspired 4-pass progressive line matcher: exact -> rstrip -> strip -> Unicode-normalized."""
    n = len(pattern)
    if n == 0 or n > len(lines):
        return None
    limit = len(lines) - n + 1

    # Pass 1: exact
    for i in range(limit):
        if lines[i : i + n] == pattern:
            return i, i + n
    # Pass 2: rstrip
    pat_r = [p.rstrip() for p in pattern]
    for i in range(limit):
        if all(lines[i + k].rstrip() == pat_r[k] for k in range(n)):
            return i, i + n
    # Pass 3: strip
    pat_s = [p.strip() for p in pattern]
    for i in range(limit):
        if all(lines[i + k].strip() == pat_s[k] for k in range(n)):
            return i, i + n
    # Pass 4: Unicode-normalized strip
    pat_u = [p.strip().translate(_PUNCT_TRANS) for p in pattern]
    for i in range(limit):
        if all(lines[i + k].strip().translate(_PUNCT_TRANS) == pat_u[k] for k in range(n)):
            return i, i + n
    return None


def _closest_snippet(text: str, target: str) -> str:
    lines = text.splitlines()
    first = (target.splitlines() or [""])[0].strip()
    if not lines or not first:
        return ""
    best_idx = 0
    best_score = 0.0
    for i, line in enumerate(lines):
        score = difflib.SequenceMatcher(None, first, line.strip()).ratio()
        if score > best_score:
            best_score = score
            best_idx = i
    if best_score < 0.35:
        return ""
    lo = max(0, best_idx - 3)
    hi = min(len(lines), best_idx + 6)
    return "\nClosest lines:\n" + "\n".join(f"{j + 1}: {lines[j]}" for j in range(lo, hi))


def _check_syntax(fpath: pathlib.Path, content: str) -> str:
    suf = fpath.suffix.lower()
    if suf == ".py":
        try:
            ast.parse(content, filename=str(fpath))
        except SyntaxError as exc:
            return f"\n[syntax-error] {fpath.name}:{exc.lineno}:{exc.offset}: {exc.msg}"
    elif suf == ".json":
        try:
            json.loads(content)
        except json.JSONDecodeError as exc:
            return f"\n[syntax-error] {fpath.name}:{exc.lineno}:{exc.colno}: {exc.msg}"
    elif suf in (".js", ".mjs", ".cjs") and shutil.which("node"):
        try:
            proc = subprocess.run(
                ["node", "--check", str(fpath)],
                capture_output=True,
                text=True,
                timeout=5.0,
                errors="replace",
            )
            if proc.returncode != 0:
                err = (proc.stderr or proc.stdout).strip()[:300]
                return f"\n[syntax-error] {err}"
        except Exception:
            pass
    return ""


def _run_verify(root: pathlib.Path, verify_cmd: str) -> str:
    cmd = verify_cmd.strip()
    if not cmd:
        return ""
    argv = (
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", cmd]
        if os.name == "nt"
        else ["sh", "-c", cmd]
    )
    try:
        proc = subprocess.run(
            argv,
            cwd=str(root),
            capture_output=True,
            text=True,
            timeout=30.0,
            errors="replace",
        )
        out = "\n".join(p.rstrip() for p in (proc.stdout, proc.stderr) if p and p.strip())
        lines = out.splitlines()
        if len(lines) > 60:
            out = "\n".join(lines[:15] + [f"... [{len(lines) - 55} lines omitted] ..."] + lines[-40:])
        return f"\n[verify exit={proc.returncode}]\n{out}" if out else f"\n[verify exit={proc.returncode}]"
    except subprocess.TimeoutExpired:
        return "\n[verify exit=timeout(30s)]"


def _apply_edit(fpath: pathlib.Path, target: str, replacement: str) -> tuple[str, str]:
    text = fpath.read_text(encoding="utf-8")
    if target in text:
        updated = text.replace(target, replacement, 1)
        idx = text.find(target)
        start_line = text[:idx].count("\n")
    else:
        lines = text.splitlines(keepends=True)
        pat_lines = target.splitlines()
        if target.endswith("\n"):
            # match line-by-line cleanly
            pass
        hit = _seek_line_sequence([l.rstrip("\r\n") for l in lines], pat_lines)
        if hit is None:
            hint = _closest_snippet(text, target)
            raise ValueError(f"Target substring not found in {fpath}.{hint}")
        s, e = hit
        rep_lines = replacement.splitlines(keepends=True)
        if replacement and not replacement.endswith(("\n", "\r")) and lines[e - 1].endswith("\n"):
            rep_lines[-1] = rep_lines[-1] + "\n"
        updated_lines = lines[:s] + rep_lines + lines[e:]
        updated = "".join(updated_lines)
        start_line = s

    fpath.write_text(updated, encoding="utf-8")
    u_lines = updated.splitlines()
    lo = max(0, start_line - 2)
    hi = min(len(u_lines), start_line + max(1, len(replacement.splitlines())) + 3)
    ctx = "\n".join(f"{j + 1}: {u_lines[j]}" for j in range(lo, hi))
    syntax = _check_syntax(fpath, updated)
    return ctx, syntax


def make_fs_tools(workspace_root: pathlib.Path) -> tuple[ToolSpec, ...]:
    root = workspace_root.resolve()
    read_file_state: dict[str, int] = {}

    def _record_read(fpath: pathlib.Path) -> None:
        try:
            read_file_state[str(fpath.resolve())] = fpath.stat().st_mtime_ns
        except OSError:
            pass

    def _check_not_stale(fpath: pathlib.Path) -> None:
        key = str(fpath.resolve())
        prev = read_file_state.get(key)
        if prev is None or not fpath.is_file():
            return
        try:
            cur = fpath.stat().st_mtime_ns
        except OSError:
            return
        if cur != prev:
            raise ValueError(
                f"File has been modified externally since it was last read: {fpath}. "
                "Call `read_file` again before editing."
            )

    def read_file(path: str, start_line: int = 1, end_line: int = 2000) -> str:
        """Read a UTF-8 text file with 1-indexed inclusive line numbers."""
        target = _resolve(root, path)
        if not target.is_file():
            raise FileNotFoundError(f"File not found: {path}")
        _record_read(target)
        lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
        s = max(1, start_line) - 1
        e = min(len(lines), max(s + 1, end_line))
        return "\n".join(f"{i + 1}: {lines[i]}" for i in range(s, e))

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

    def write_file(path: str, content: str, verify_cmd: str = "") -> str:
        """Write UTF-8 text to `path`, run syntax check, and optionally run `verify_cmd`."""
        target = _resolve(root, path)
        _check_not_stale(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        _record_read(target)
        syntax = _check_syntax(target, content)
        verify = _run_verify(root, verify_cmd) if not syntax else ""
        return f"Wrote {len(content.encode('utf-8'))} bytes to {target}{syntax}{verify}"

    def edit_file(
        path: str,
        target: str,
        replacement: str,
        verify_cmd: str = "",
        replace_all: bool = False,
    ) -> str:
        """Replace `target` with `replacement` in `path` (4-pass fuzzy match + syntax + optional verify_cmd)."""
        fpath = _resolve(root, path)
        if not fpath.is_file():
            raise FileNotFoundError(f"File not found: {path}")
        _check_not_stale(fpath)
        if replace_all:
            raw = fpath.read_text(encoding="utf-8", errors="replace")
            count = raw.count(target)
            if count == 0:
                raise ValueError(f"Target substring not found in {fpath}")
            updated = raw.replace(target, replacement)
            fpath.write_text(updated, encoding="utf-8")
            _record_read(fpath)
            syntax = _check_syntax(fpath, updated)
            verify = _run_verify(root, verify_cmd) if not syntax else ""
            return f"Replaced {count} occurrences in {fpath}{syntax}{verify}"
        ctx, syntax = _apply_edit(fpath, target, replacement)
        _record_read(fpath)
        verify = _run_verify(root, verify_cmd) if not syntax else ""
        return f"Replaced 1 occurrence in {fpath}\n{ctx}{syntax}{verify}"

    def multi_edit(edits: list[dict[str, str]], verify_cmd: str = "") -> str:
        """Apply multiple {path, target, replacement} edits in one tool call (+ optional verify_cmd)."""
        reports: list[str] = []
        any_syntax = False
        for item in edits[:20]:
            p = str(item.get("path", ""))
            tgt = str(item.get("target", ""))
            rep = str(item.get("replacement", ""))
            fpath = _resolve(root, p)
            if not fpath.is_file():
                raise FileNotFoundError(f"File not found: {p}")
            ctx, syntax = _apply_edit(fpath, tgt, rep)
            if syntax:
                any_syntax = True
            reports.append(f"Edited {p}:\n{ctx}{syntax}")
        verify = _run_verify(root, verify_cmd) if (verify_cmd and not any_syntax) else ""
        return "\n\n".join(reports) + verify

    def apply_patch(path: str, diff_text: str, verify_cmd: str = "") -> str:
        """Apply a multi-hunk unified diff (`@@ -old +new @@`) to `path` atomically (+ optional verify_cmd)."""
        fpath = _resolve(root, path)
        if not fpath.is_file():
            raise FileNotFoundError(f"File not found: {path}")
        orig_text = fpath.read_text(encoding="utf-8", errors="replace")
        trailing_nl = orig_text.endswith("\n")
        lines = orig_text.splitlines()

        hunk_re = re.compile(r"^@@\s+-(\d+)(?:,\d+)?\s+\+(\d+)(?:,\d+)?\s+@@")
        diff_lines = diff_text.splitlines()
        hunks: list[tuple[int, list[str], list[str]]] = []
        i = 0
        while i < len(diff_lines):
            ln = diff_lines[i]
            m = hunk_re.match(ln)
            if not m:
                i += 1
                continue
            start_hint = max(0, int(m.group(1)) - 1)
            old_block: list[str] = []
            new_block: list[str] = []
            i += 1
            while i < len(diff_lines) and not diff_lines[i].startswith("@@"):
                dl = diff_lines[i]
                if dl.startswith("\\ No newline"):
                    i += 1
                    continue
                if dl.startswith("-"):
                    old_block.append(dl[1:])
                elif dl.startswith("+"):
                    new_block.append(dl[1:])
                elif dl.startswith(" "):
                    old_block.append(dl[1:])
                    new_block.append(dl[1:])
                else:
                    old_block.append(dl)
                    new_block.append(dl)
                i += 1
            hunks.append((start_hint, old_block, new_block))

        if not hunks:
            raise ValueError("No valid @@ hunk headers found in diff_text.")

        offset = 0
        applied = 0
        for start_hint, old_block, new_block in hunks:
            span = _seek_line_sequence(lines, old_block)
            if span is None:
                raise ValueError(f"Hunk failed to match at line {start_hint + 1}: {old_block[:2]}")
            s_idx, e_idx = span
            lines = lines[:s_idx] + new_block + lines[e_idx:]
            offset += len(new_block) - (e_idx - s_idx)
            applied += 1

        updated = "\n".join(lines) + ("\n" if trailing_nl or (lines and orig_text == "") else "")
        fpath.write_text(updated, encoding="utf-8")
        syntax = _check_syntax(fpath, updated)
        verify = _run_verify(root, verify_cmd) if (verify_cmd and not syntax) else ""
        return f"Applied {applied} hunk(s) to {fpath}{syntax}{verify}"

    def glob_files(pattern: str = "*", max_results: int = 250, path: str = "") -> str:
        """Find files under workspace (or optional `path`) matching glob `pattern`."""
        search_root = _resolve(root, path) if path and path.strip() else root
        if not search_root.exists():
            return f"ERROR: directory not found: {path}"
        matches: list[str] = []
        cap = max(1, min(max_results, 1000))
        for dirpath, dirnames, filenames in os.walk(search_root):
            dirnames[:] = [d for d in dirnames if d not in _SKIP_DIRS]
            base = pathlib.Path(dirpath)
            for fname in filenames:
                rel = (base / fname).relative_to(search_root).as_posix()
                if fnmatch.fnmatch(rel, pattern) or fnmatch.fnmatch(fname, pattern):
                    matches.append(rel)
                    if len(matches) >= cap:
                        return "\n".join(matches) + f"\n... [capped at {cap}]"
        return "\n".join(matches) if matches else "(no matches)"

    def grep_text(pattern: str, glob: str = "*", max_matches: int = 250, context_lines: int = 0, path: str = "") -> str:
        """Search workspace (or optional `path`) with regex `pattern` and optional `context_lines`."""
        search_root = _resolve(root, path) if path and path.strip() else root
        if not search_root.exists():
            return f"ERROR: path not found: {path}"
        regex = re.compile(pattern)
        hits: list[str] = []
        cap = max(1, min(max_matches, 1000))
        ctx_n = max(0, min(context_lines, 5))
        if search_root.is_file():
            file_iter = [(search_root.parent, [search_root.name])]
        else:
            file_iter = None
        walker = (
            ((str(p), [], fns) for p, fns in file_iter)
            if file_iter is not None
            else os.walk(search_root)
        )
        for dirpath, dirnames, filenames in walker:
            dirnames[:] = [d for d in dirnames if d not in _SKIP_DIRS]
            base = pathlib.Path(dirpath)
            for fname in filenames:
                fpath = base / fname
                rel = fname if search_root.is_file() else fpath.relative_to(search_root).as_posix()
                if glob != "*" and not (fnmatch.fnmatch(rel, glob) or fnmatch.fnmatch(fname, glob)):
                    continue
                try:
                    if fpath.stat().st_size > 1_000_000:
                        continue
                    lines = fpath.read_text(encoding="utf-8", errors="ignore").splitlines()
                except OSError:
                    continue
                for idx, line in enumerate(lines, 1):
                    if regex.search(line):
                        if ctx_n == 0:
                            hits.append(f"{rel}:{idx}: {line[:500]}")
                        else:
                            lo = max(1, idx - ctx_n)
                            hi = min(len(lines), idx + ctx_n)
                            snippet = "\n".join(f"  {j}: {lines[j - 1][:500]}" for j in range(lo, hi + 1))
                            hits.append(f"{rel}:{idx}:\n{snippet}")
                        if len(hits) >= cap:
                            return "\n".join(hits) + f"\n... [capped at {cap}]"
        return "\n".join(hits) if hits else "(no matches)"

    def _schema(props: dict[str, Any], req: list[str]) -> dict[str, Any]:
        return {"type": "object", "properties": props, "required": req}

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
                        kind = "class" if isinstance(child, ast.ClassDef) else ("async def" if isinstance(child, ast.AsyncFunctionDef) else "def")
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

    def create_worktree(branch_name: str, base_ref: str = "HEAD") -> str:
        """Create an isolated git worktree under `.micro_harness_data/worktrees/<branch>`."""
        clean = re.sub(r"[^A-Za-z0-9_.-]+", "-", (branch_name or "").strip()).strip("-")
        if not clean:
            return "ERROR: branch_name is required."
        wt_dir = root / ".micro_harness_data" / "worktrees" / clean
        wt_dir.parent.mkdir(parents=True, exist_ok=True)
        proc = subprocess.run(
            ["git", "worktree", "add", "-b", clean, str(wt_dir), base_ref or "HEAD"],
            cwd=str(root),
            capture_output=True,
            text=True,
            timeout=20.0,
            errors="replace",
        )
        if proc.returncode != 0:
            return f"ERROR: git worktree add failed: {(proc.stderr or proc.stdout).strip()}"
        return f"Created worktree {wt_dir} on branch {clean}"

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
                {"path": {"type": "string"}, "start_line": {"type": "integer"}, "end_line": {"type": "integer"}},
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
            name="write_file",
            fn=write_file,
            description=(
                "Writes a file to the local filesystem, overwriting if one exists (with syntax check and optional verify_cmd).\n\n"
                "When to use: creating a new file, or fully replacing one you've already read. For partial changes, use `edit_file` instead."
            ),
            parameters=_schema(
                {"path": {"type": "string"}, "content": {"type": "string"}, "verify_cmd": {"type": "string"}},
                ["path", "content"],
            ),
            access="write",
        ),
        ToolSpec(
            name="edit_file",
            fn=edit_file,
            description=(
                "Performs exact string replacement in a file (with 4-pass fuzzy fallback, syntax check, and optional verify_cmd).\n\n"
                "- Read the file in this conversation before editing.\n"
                "- `target` must match the file accurately, including indentation, and be unique."
            ),
            parameters=_schema(
                {
                    "path": {"type": "string"},
                    "target": {"type": "string"},
                    "replacement": {"type": "string"},
                    "verify_cmd": {"type": "string"},
                    "replace_all": {"type": "boolean"},
                },
                ["path", "target", "replacement"],
            ),
            access="write",
        ),
        ToolSpec(
            name="multi_edit",
            fn=multi_edit,
            description="Apply multiple {path, target, replacement} edits across files in one call (+ optional verify_cmd).",
            parameters=_schema(
                {
                    "edits": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "path": {"type": "string"},
                                "target": {"type": "string"},
                                "replacement": {"type": "string"},
                            },
                            "required": ["path", "target", "replacement"],
                        },
                    },
                    "verify_cmd": {"type": "string"},
                },
                ["edits"],
            ),
            access="write",
        ),
        ToolSpec(
            name="glob_files",
            fn=glob_files,
            description='Fast file pattern matching. Supports glob patterns like "**/*.js" or "src/**/*.ts" in the workspace or optional `path`.',
            parameters=_schema({"pattern": {"type": "string"}, "path": {"type": "string"}, "max_results": {"type": "integer"}}, []),
            access="read",
        ),
        ToolSpec(
            name="grep_text",
            fn=grep_text,
            description="Content search using regex (+ optional `path` and `context_lines`). Prefer this over `grep`/`rg` via `run_shell`.",
            parameters=_schema(
                {
                    "pattern": {"type": "string"},
                    "path": {"type": "string"},
                    "glob": {"type": "string"},
                    "max_matches": {"type": "integer"},
                    "context_lines": {"type": "integer"},
                },
                ["pattern"],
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
        ToolSpec(
            name="apply_patch",
            fn=apply_patch,
            description="Apply a multi-hunk unified diff (@@ ... @@) to a file in 1 call (+ optional verify_cmd).",
            parameters=_schema(
                {
                    "path": {"type": "string"},
                    "diff_text": {"type": "string"},
                    "verify_cmd": {"type": "string"},
                },
                ["path", "diff_text"],
            ),
            access="write",
        ),
        ToolSpec(
            name="create_worktree",
            fn=create_worktree,
            description="Create an isolated git worktree under .micro_harness_data/worktrees/<branch>.",
            parameters=_schema(
                {"branch_name": {"type": "string"}, "base_ref": {"type": "string"}},
                ["branch_name"],
            ),
            access="write",
        ),
    )
