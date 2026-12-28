# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/extensibility/skills.py - Lazy SKILL.md loader.

"""Lazy SKILL.md loader.

Discovers only skill metadata (`name`, `description`, `path`) on scan so idle
skills consume zero prompt tokens. Reads the full body and emits a durable
`context.injection` event (`source: "skill"`) only when explicitly activated.
"""

from __future__ import annotations

from dataclasses import dataclass
import pathlib
import re
from typing import Any

from ..core.events import EventBus
from ..core.types import StreamEvent

_FM_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n", re.DOTALL)


@dataclass(slots=True)
class SkillMeta:
    name: str
    description: str
    path: pathlib.Path
    plugin: str = ""

    @property
    def slash_name(self) -> str:
        return f"{self.plugin}:{self.name}" if self.plugin and ":" not in self.name else self.name

    def to_dict(self) -> dict[str, str]:
        return {
            "name": self.name,
            "slash_name": self.slash_name,
            "plugin": self.plugin,
            "description": self.description,
            "path": str(self.path),
        }


def _parse_frontmatter(text: str, fallback_name: str) -> tuple[str, str]:
    m = _FM_RE.match(text)
    if not m:
        return fallback_name, ""
    name = fallback_name
    desc = ""
    for line in m.group(1).splitlines():
        if line.startswith("name:"):
            name = line.split(":", 1)[1].strip().strip('"').strip("'")
        elif line.startswith("description:"):
            desc = line.split(":", 1)[1].strip().strip('"').strip("'")
    return name, desc


_SKIP_MD_NAMES = {
    "readme.md",
    "index.md",
    "changelog.md",
    "contributing.md",
    "license.md",
    "day1_setup.md",
    "quick_reference.md",
}


def _extract_md_meta(path: pathlib.Path, *, is_skill_md: bool) -> SkillMeta | None:
    try:
        head = path.read_text(encoding="utf-8", errors="replace")[:2048]
    except OSError:
        return None
    fallback_name = path.parent.name if is_skill_md else path.stem
    name, desc = _parse_frontmatter(head, fallback_name)
    if not desc:
        lines = [ln.strip() for ln in head.splitlines() if ln.strip() and not ln.strip().startswith("---")]
        title = ""
        trigger = ""
        for ln in lines[:12]:
            if ln.startswith("# SKILL:") and not title:
                title = ln.replace("# SKILL:", "").strip()
            elif "Trigger:" in ln and not trigger:
                trigger = ln.split("Trigger:", 1)[1].strip()
            elif ln.startswith("#") and not title:
                title = ln.lstrip("#").strip()
            elif not title and not ln.startswith("---"):
                title = ln[:160]
        desc = " | ".join(p for p in (title, trigger) if p)[:240]
    return SkillMeta(name=name, description=desc, path=path.resolve())


class SkillRegistry:
    """Zero-bloat lazy registry of SKILL.md and markdown skill files."""

    def __init__(self, dirs: list[str | pathlib.Path] | None = None) -> None:
        self._skills: dict[str, SkillMeta] = {}
        self._aliases: dict[str, str] = {}
        for d in dirs or ():
            self.scan(d)

    def _register(self, meta: SkillMeta) -> None:
        key = meta.slash_name
        self._skills[key] = meta
        self._aliases[key.lower()] = key
        self._aliases.setdefault(meta.name.lower(), key)

    def scan(self, directory: str | pathlib.Path, *, plugin: str = "") -> int:
        root = pathlib.Path(directory)
        if not root.is_dir():
            return 0
        added = 0
        seen_paths: set[pathlib.Path] = set()
        for skill_md in sorted(root.rglob("SKILL.md")):
            res = skill_md.resolve()
            if res in seen_paths:
                continue
            seen_paths.add(res)
            meta = _extract_md_meta(skill_md, is_skill_md=True)
            if meta is not None:
                meta.plugin = plugin
                self._register(meta)
                added += 1
        for md_file in sorted(root.rglob("*.md")):
            if md_file.name.lower() in _SKIP_MD_NAMES or md_file.name == "SKILL.md":
                continue
            parts_lower = {p.lower() for p in md_file.relative_to(root).parts[:-1]}
            if not (parts_lower & {"skill_files", "skills"}):
                continue
            res = md_file.resolve()
            if res in seen_paths:
                continue
            seen_paths.add(res)
            meta = _extract_md_meta(md_file, is_skill_md=False)
            if meta is not None:
                meta.plugin = plugin
                self._register(meta)
                added += 1
        return added

    def list(self) -> list[SkillMeta]:
        return list(self._skills.values())

    def get(self, name: str) -> SkillMeta | None:
        clean = (name or "").strip().lstrip("/")
        if clean in self._skills:
            return self._skills[clean]
        mapped = self._aliases.get(clean.lower())
        return self._skills.get(mapped) if mapped else None

    def load_body(self, name: str) -> dict[str, Any]:
        meta = self.get(name)
        if meta is None:
            raise KeyError(f"Unknown skill: {name!r}")
        raw_text = meta.path.read_text(encoding="utf-8", errors="replace")
        text = f"Base directory for this skill: {meta.path.parent}\n\n{raw_text}"
        return {
            "source": "skill",
            "name": meta.slash_name,
            "plugin": meta.plugin,
            "description": meta.description,
            "path": str(meta.path),
            "form": "snapshot",
            "supersedes_earlier": False,
            "sections": [{"name": f"skill:{meta.slash_name}", "text": text}],
            "text": text,
            "framed_text": f"<system-reminder>\n## Skill: {meta.slash_name}\n{text}\n</system-reminder>",
        }

    async def activate_and_emit(
        self,
        name: str,
        *,
        event_bus: EventBus,
        run_id: str,
        agent_id: str,
        session_id: str,
    ) -> dict[str, Any]:
        payload = self.load_body(name)
        await event_bus.emit(
            StreamEvent(
                type="context.injection",
                run_id=run_id,
                agent_id=agent_id,
                session_id=session_id,
                data={
                    "source": payload["source"],
                    "name": payload["name"],
                    "form": payload["form"],
                    "supersedes_earlier": payload["supersedes_earlier"],
                    "sections": payload["sections"],
                },
                durable=True,
            )
        )
        return payload


def format_available_skills(
    skills: list[SkillMeta],
    max_desc_len: int = 60,
    max_total_chars: int = 3000,
) -> str:
    """Format a compact `<available_skills>` catalog block bounded by character budget."""
    if not skills:
        return ""
    lines = ["<available_skills>"]
    total = len(lines[0])
    sorted_skills = sorted(skills, key=lambda x: x.slash_name)
    for idx, s in enumerate(sorted_skills):
        desc = re.sub(r"\s+", " ", (s.description or "").strip())
        if len(desc) > max_desc_len:
            desc = desc[: max_desc_len - 3].rstrip() + "..."
        line = f"- {s.slash_name}: {desc}" if desc else f"- {s.slash_name}"
        if total + len(line) + 1 > max_total_chars and idx > 0:
            rem = len(sorted_skills) - idx
            lines.append(f"... (+{rem} more skills; call skill(name) to load)")
            break
        lines.append(line)
        total += len(line) + 1
    lines.append("</available_skills>")
    return "\n".join(lines)


def make_skill_tool(
    registry: SkillRegistry,
    *,
    event_bus: EventBus,
    run_id: str,
    agent_id: str,
    session_id: str,
) -> Any:
    """Create the model-facing `skill(name)` ToolSpec."""
    from ..tools.base import ToolSpec

    async def skill(name: str) -> str:
        """Load the full instructions for a skill from `<available_skills>`."""
        clean = (name or "").strip()
        if not clean:
            return "ERROR: skill name is required."
        try:
            payload = await registry.activate_and_emit(
                clean,
                event_bus=event_bus,
                run_id=run_id,
                agent_id=agent_id,
                session_id=session_id,
            )
            return f"Loaded skill '{payload['name']}' ({payload['path']}):\n\n{payload['text']}"
        except KeyError:
            avail = ", ".join(sorted(s.name for s in registry.list())) or "(none)"
            return f"ERROR: Unknown skill {clean!r}. Available skills: {avail}"

    return ToolSpec(
        name="skill",
        fn=skill,
        description=(
            "Invoke a skill.\n\n"
            "A skill is a packaged set of instructions for a particular kind of task. "
            "Available skills appear in `<available_skills>` with one-line descriptions. "
            "When the task at hand is one a listed skill covers, call this tool first with the exact name (no leading slash)."
        ),
        parameters={
            "type": "object",
            "properties": {"name": {"type": "string", "description": "Exact skill name from <available_skills>."}},
            "required": ["name"],
        },
        access="read",
    )
