# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/tools/GrepTool/tool.py - GrepTool (`grep_text`) powered by native ripgrep with 20s timeout + partial results.

"""Content search tool (`grep_text`) built on native `rg` (with pure-Python fallback), 20s timeout, and partial results."""

from __future__ import annotations

import fnmatch
import os
import pathlib
import re
import time

from ..base import ToolSpec
from ..shared.fs_helpers import _SKIP_DIRS, _resolve
from ..shared.ripgrep import (
    VCS_EXCLUDES,
    WINDOWS_SYSTEM_SKIP_DIRS,
    get_search_timeout_seconds,
    run_ripgrep,
    split_glob_patterns,
)

_MAX_LINE_DISPLAY_CHARS = 500

_TYPE_EXTS: dict[str, tuple[str, ...]] = {
    "py": (".py", ".pyi"),
    "js": (".js", ".mjs", ".cjs", ".jsx"),
    "ts": (".ts", ".tsx", ".mts", ".cts"),
    "rust": (".rs",),
    "rs": (".rs",),
    "go": (".go",),
    "java": (".java",),
    "json": (".json",),
    "md": (".md", ".mdx"),
    "yaml": (".yml", ".yaml"),
    "html": (".html", ".htm"),
    "css": (".css", ".scss"),
    "sh": (".sh", ".bash", ".zsh"),
}

_TIMEOUT_PARTIAL_HEADER = (
    "The search stopped before it finished, most likely at its time limit, so these results are incomplete: "
    "more matches may exist. Search a more specific path or pattern.\n\n"
)


def _format_content_line(line: str, *, only_matching: bool) -> str:
    """Omit ultra-long minified lines (matching claude-code `[Omitted long matching line]`)."""
    if only_matching or len(line) <= _MAX_LINE_DISPLAY_CHARS:
        return line
    # Preserve `path:lineno:` or `lineno:` prefix when omitting long minified lines
    m = re.match(r"^((?:[A-Za-z]:)?[^:]*:\d+[:\-]|\d+[:\-])", line)
    if m:
        return f"{m.group(1)}[Omitted long matching line]"
    return "[Omitted long matching line]"


def _normalize_rel_path(line: str, search_root: pathlib.Path, *, is_file: bool) -> str:
    if is_file:
        return line
    prefix_win = str(search_root) + os.sep
    prefix_posix = search_root.as_posix() + "/"
    if line.startswith(prefix_win):
        return line[len(prefix_win) :].replace("\\", "/")
    if line.startswith(prefix_posix):
        return line[len(prefix_posix) :]
    return line


def make_grep_tool(workspace_root: pathlib.Path) -> ToolSpec:
    root = workspace_root.resolve()

    def grep_text(
        pattern: str,
        glob: str = "*",
        max_matches: int = 100,
        context_lines: int = 0,
        path: str = "",
        output_mode: str = "content",
        case_insensitive: bool = False,
        multiline: bool = False,
        file_type: str = "",
        head_limit: int | None = None,
        offset: int = 0,
        before_context: int = 0,
        after_context: int = 0,
        only_matching: bool = False,
    ) -> str:
        """Content search built on ripgrep (with pure-Python fallback). Enforces 20s timeout with partial results."""
        search_root = _resolve(root, path) if path and path.strip() else root
        if not search_root.exists():
            return f"ERROR: path not found: {path}"
        mode = (output_mode or "content").strip().lower()
        if mode not in ("content", "files_with_matches", "count"):
            return f"ERROR: output_mode must be content | files_with_matches | count (got {output_mode!r})"

        eff_limit = max_matches if head_limit is None else (0 if head_limit == 0 else max(1, min(head_limit, 2000)))
        eff_offset = max(0, int(offset or 0))
        ctx_b = max(0, min(before_context or context_lines, 10))
        ctx_a = max(0, min(after_context or context_lines, 10))
        timeout_s = get_search_timeout_seconds()
        is_single_file = search_root.is_file()

        # Fast path: native ripgrep (`rg`)
        rg_args: list[str] = ["--color=never", "--hidden", "--max-filesize=5M"]
        for ex in VCS_EXCLUDES:
            rg_args.extend(["--glob", ex])
        if case_insensitive:
            rg_args.append("-i")
        if multiline:
            rg_args.extend(["-U", "--multiline-dotall"])
        if file_type and file_type.strip():
            rg_args.extend(["--type", file_type.strip().lower()])
        if glob and glob.strip() and glob.strip() != "*":
            for gp in split_glob_patterns(glob):
                rg_args.extend(["--glob", gp])

        if mode == "files_with_matches":
            rg_args.append("--files-with-matches")
        elif mode == "count":
            rg_args.append("--count")
        else:
            rg_args.append("-n")
            if is_single_file:
                rg_args.append("--with-filename")
            if only_matching:
                rg_args.append("-o")
            if ctx_b > 0:
                rg_args.extend(["-B", str(ctx_b)])
            if ctx_a > 0:
                rg_args.extend(["-A", str(ctx_a)])

        # Pass pattern with -e so patterns starting with '-' work safely
        rg_args.extend(["-e", pattern])

        rg_res = run_ripgrep(
            rg_args,
            target="." if not is_single_file else str(search_root),
            cwd=str(search_root) if not is_single_file else str(search_root.parent),
            timeout_seconds=timeout_s,
            max_lines=max(5000, (eff_limit or 2000) + eff_offset + 500),
        )

        if rg_res is not None:
            # Handle invalid regex syntax reported by rg (exit code 2 with regex parse error)
            if rg_res.returncode == 2 and not rg_res.lines and "regex parse error" in rg_res.stderr.lower():
                return f"ERROR: invalid regex pattern: {rg_res.stderr[:300]}"

            if rg_res.timed_out and not rg_res.lines:
                return (
                    f"Ripgrep search timed out after {int(timeout_s)} seconds. "
                    "The search may have matched files but did not complete in time. "
                    "Try searching a more specific path or pattern."
                )

            cleaned_rows: list[str] = []
            for ln in rg_res.lines:
                if is_single_file and ln.startswith(str(search_root) + ":"):
                    ln = search_root.name + ln[len(str(search_root)) :]
                else:
                    ln = _normalize_rel_path(ln, search_root, is_file=is_single_file)
                    if ln.startswith("./") or ln.startswith(".\\"):
                        ln = ln[2:]
                    if os.sep == "\\" and mode != "content":
                        ln = ln.replace("\\", "/")
                    elif os.sep == "\\" and mode == "content":
                        # Normalize path separator before first `:lineno:`
                        m_sep = re.match(r"^([^:]+)(:\d+[:\-].*)$", ln)
                        if m_sep:
                            ln = m_sep.group(1).replace("\\", "/") + m_sep.group(2)
                if mode == "content":
                    # Normalize match lines (`file:line:text`) and context lines (`file-line-text`), safe for hyphenated filenames
                    m_fmt = re.match(r"^((?:[A-Za-z]:)?[^:]+):(\d+):(.*)$", ln)
                    if not m_fmt and (ctx_b > 0 or ctx_a > 0):
                        m_fmt = re.match(r"^(.+?)-(\d+)-(.*)$", ln)
                    if m_fmt:
                        body_txt = m_fmt.group(3)
                        sep_sp = "" if body_txt.startswith(" ") else " "
                        ln = f"{m_fmt.group(1)}:{m_fmt.group(2)}:{sep_sp}{body_txt}"
                    ln = _format_content_line(ln, only_matching=only_matching)
                elif mode == "count":
                    m_cnt = re.match(r"^(.+):(\d+)$", ln)
                    if m_cnt:
                        ln = f"{m_cnt.group(1)}: {m_cnt.group(2)}"
                cleaned_rows.append(ln)

            if not cleaned_rows:
                return "(no matches)"
            sliced = cleaned_rows[eff_offset:] if eff_limit == 0 else cleaned_rows[eff_offset : eff_offset + eff_limit]
            was_truncated = eff_limit > 0 and (len(cleaned_rows) - eff_offset) > eff_limit
            if was_truncated:
                sliced.append(f"... [truncated at limit={eff_limit}, offset={eff_offset}, total={len(cleaned_rows)}]")
            body = "\n".join(sliced)
            return (_TIMEOUT_PARTIAL_HEADER + body) if rg_res.timed_out else body

        # Pure-Python fallback (when `rg` is unavailable) with 20s deadline + partial results + !negation globs
        flags = (re.IGNORECASE if case_insensitive else 0) | (re.MULTILINE | re.DOTALL if multiline else 0)
        try:
            regex = re.compile(pattern, flags)
        except re.error as exc:
            return f"ERROR: invalid regex pattern: {exc}"

        allowed_exts = _TYPE_EXTS.get((file_type or "").strip().lower())
        raw_globs = split_glob_patterns(glob) if (glob and glob != "*") else []
        inc_globs = [g for g in raw_globs if not g.startswith("!")]
        exc_globs = [g[1:] for g in raw_globs if g.startswith("!") and len(g) > 1]

        deadline = time.monotonic() + timeout_s
        timed_out = False
        walker = ((str(search_root.parent), [], [search_root.name]) for _ in range(1)) if is_single_file else os.walk(search_root)

        rows: list[str] = []
        for dirpath, dirnames, filenames in walker:
            if time.monotonic() >= deadline:
                timed_out = True
                break
            dirnames[:] = [
                d
                for d in dirnames
                if d not in _SKIP_DIRS and (os.name != "nt" or d not in WINDOWS_SYSTEM_SKIP_DIRS)
            ]
            base = pathlib.Path(dirpath)
            for fname in filenames:
                if time.monotonic() >= deadline:
                    timed_out = True
                    break
                fpath = base / fname
                rel = fname if is_single_file else fpath.relative_to(search_root).as_posix()
                if inc_globs and not any(fnmatch.fnmatch(rel, g) or fnmatch.fnmatch(fname, g) for g in inc_globs):
                    continue
                if exc_globs and any(fnmatch.fnmatch(rel, g) or fnmatch.fnmatch(fname, g) for g in exc_globs):
                    continue
                if allowed_exts is not None and fpath.suffix.lower() not in allowed_exts:
                    continue
                try:
                    if fpath.stat().st_size > 2_000_000:
                        continue
                    text = fpath.read_text(encoding="utf-8", errors="ignore")
                except OSError:
                    continue

                if multiline:
                    found = list(regex.finditer(text))
                    if not found:
                        continue
                    if mode == "files_with_matches":
                        rows.append(rel)
                    elif mode == "count":
                        rows.append(f"{rel}: {len(found)}")
                    else:
                        for m in found:
                            ln_no = text[: m.start()].count("\n") + 1
                            snippet = m.group(0) if only_matching else m.group(0).splitlines()[0]
                            rows.append(_format_content_line(f"{rel}:{ln_no}: {snippet}", only_matching=only_matching))
                    continue

                lines = text.splitlines()
                file_match_count = 0
                for idx, line in enumerate(lines, 1):
                    m = regex.search(line)
                    if m:
                        file_match_count += 1
                        if mode == "files_with_matches":
                            rows.append(rel)
                            break
                        if mode == "content":
                            if only_matching:
                                for om in regex.finditer(line):
                                    rows.append(f"{rel}:{idx}: {om.group(0)}")
                            elif ctx_b == 0 and ctx_a == 0:
                                rows.append(_format_content_line(f"{rel}:{idx}: {line}", only_matching=False))
                            else:
                                lo = max(1, idx - ctx_b)
                                hi = min(len(lines), idx + ctx_a)
                                snippet = "\n".join(f"  {j}: {lines[j - 1][:500]}" for j in range(lo, hi + 1))
                                rows.append(f"{rel}:{idx}:\n{snippet}")
                if mode == "count" and file_match_count > 0:
                    rows.append(f"{rel}: {file_match_count}")
            if timed_out:
                break

        if timed_out and not rows:
            return (
                f"Ripgrep search timed out after {int(timeout_s)} seconds. "
                "The search may have matched files but did not complete in time. "
                "Try searching a more specific path or pattern."
            )
        if not rows:
            return "(no matches)"
        sliced = rows[eff_offset:] if eff_limit == 0 else rows[eff_offset : eff_offset + eff_limit]
        was_truncated = eff_limit > 0 and (len(rows) - eff_offset) > eff_limit
        if was_truncated:
            sliced.append(f"... [truncated at limit={eff_limit}, offset={eff_offset}, total={len(rows)}]")
        body = "\n".join(sliced)
        return (_TIMEOUT_PARTIAL_HEADER + body) if timed_out else body

    return ToolSpec(
        name="grep_text",
        fn=grep_text,
        description=(
            "Fast native ripgrep (`rg`) content search across the workspace or any `path` (automatically skips `.git`, `node_modules`, `.venv`, `__pycache__`, `site-packages`; 20s timeout with partial results). "
            "Use `output_mode: \"files_with_matches\"` for broad file discovery (fast & compact), `output_mode: \"content\"` to inspect matching lines, "
            "`only_matching: true` (`-o`) for minified files, and `glob` filters (supports `!pattern` exclusions and `*.{py,ts}` braces)."
        ),
        parameters={
            "type": "object",
            "properties": {
                "pattern": {"type": "string"},
                "path": {"type": "string", "description": "Optional directory or file path to search (absolute or relative to workspace)."},
                "glob": {"type": "string", "description": "Glob filter (supports `!pattern` negation and `{a,b}` braces)."},
                "output_mode": {
                    "type": "string",
                    "enum": ["files_with_matches", "content", "count"],
                    "description": "Use 'files_with_matches' for broad searches, 'content' for matching lines, or 'count'.",
                },
                "case_insensitive": {"type": "boolean"},
                "only_matching": {"type": "boolean", "description": "Print only the matched part of each line (`rg -o`)."},
                "multiline": {"type": "boolean"},
                "file_type": {"type": "string"},
                "head_limit": {"type": "integer"},
                "offset": {"type": "integer"},
                "before_context": {"type": "integer"},
                "after_context": {"type": "integer"},
                "max_matches": {"type": "integer"},
                "context_lines": {"type": "integer"},
            },
            "required": ["pattern"],
        },
        access="read",
        timeout_seconds=30.0,
    )
