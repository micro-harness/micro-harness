# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/context/output_styles.py - Built-in and custom Markdown output styles loader.

"""Output style registry loading built-in styles + `.micro_harness/output-styles/*.md`."""

from __future__ import annotations

from dataclasses import dataclass
import pathlib
import re


@dataclass(frozen=True, slots=True)
class OutputStyleConfig:
    name: str
    description: str
    prompt: str
    source: str = "builtin"
    keep_coding_instructions: bool = True


BUILTIN_OUTPUT_STYLES: dict[str, OutputStyleConfig] = {
    "default": OutputStyleConfig(
        name="default",
        description="Balanced, direct engineering responses.",
        prompt="",
        source="builtin",
    ),
    "concise": OutputStyleConfig(
        name="concise",
        description="Ultra-brief answers focusing only on code, commands, and outcomes.",
        prompt="Output style: concise. Minimize prose; prefer terse bullets, exact paths, and short code diffs.",
        source="builtin",
    ),
    "explanatory": OutputStyleConfig(
        name="explanatory",
        description="Educational style explaining architectural trade-offs and implementation choices.",
        prompt="Output style: explanatory. Briefly explain why each architectural choice or fix works alongside the change.",
        source="builtin",
    ),
}

_FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n(.*)$", re.DOTALL)


def _parse_style_markdown(raw: str, fallback_name: str, source: str) -> OutputStyleConfig:
    fm: dict[str, str] = {}
    body = raw
    m = _FRONTMATTER_RE.match(raw)
    if m:
        body = m.group(2)
        for line in m.group(1).splitlines():
            if ":" in line:
                k, _, v = line.partition(":")
                fm[k.strip().lower()] = v.strip().strip('"').strip("'")
    name = (fm.get("name") or fallback_name).strip()
    desc = fm.get("description") or f"Custom {name} output style"
    keep_raw = fm.get("keep-coding-instructions", "true").lower()
    keep = keep_raw not in ("false", "0", "no")
    return OutputStyleConfig(
        name=name,
        description=desc,
        prompt=body.strip(),
        source=source,
        keep_coding_instructions=keep,
    )


def load_output_styles(workspace_root: pathlib.Path | None = None) -> dict[str, OutputStyleConfig]:
    """Load built-in styles merged with `~/.micro_harness/output-styles/*.md` and `<workspace>/.micro_harness/output-styles/*.md`."""
    styles: dict[str, OutputStyleConfig] = dict(BUILTIN_OUTPUT_STYLES)
    candidates: list[tuple[pathlib.Path, str]] = [
        (pathlib.Path.home() / ".micro_harness" / "output-styles", "user"),
    ]
    if workspace_root is not None:
        candidates.append((pathlib.Path(workspace_root) / ".micro_harness" / "output-styles", "project"))

    for directory, source in candidates:
        if not directory.is_dir():
            continue
        for md in sorted(directory.glob("*.md")):
            try:
                cfg = _parse_style_markdown(md.read_text(encoding="utf-8", errors="replace"), md.stem, source)
                styles[cfg.name.lower()] = cfg
            except OSError:
                continue
    return styles


def resolve_output_style(name: str, workspace_root: pathlib.Path | None = None) -> OutputStyleConfig | None:
    return load_output_styles(workspace_root).get((name or "default").strip().lower())
