# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/core/skills.py - Lazy SKILL.md loader adapted from deepseek-harness/packages/skill.

"""Lazy SKILL.md loader adapted from deepseek-harness/packages/skill.

Discovers only skill metadata (`name`, `description`, `path`) on scan so idle
skills consume zero prompt tokens. Reads the full body and emits a durable
`context.injection` event (`source: "skill"`) only when explicitly activated.
"""

from __future__ import annotations

from dataclasses import dataclass
import pathlib
import re
from typing import Any

from .events import EventBus
from .types import StreamEvent

_FM_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n", re.DOTALL)


@dataclass(slots=True)
class SkillMeta:
    name: str
    description: str
    path: pathlib.Path

    def to_dict(self) -> dict[str, str]:
        return {"name": self.name, "description": self.description, "path": str(self.path)}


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


class SkillRegistry:
    """Zero-bloat lazy registry of SKILL.md files."""

    def __init__(self, dirs: list[str | pathlib.Path] | None = None) -> None:
        self._skills: dict[str, SkillMeta] = {}
        for d in dirs or ():
            self.scan(d)

    def scan(self, directory: str | pathlib.Path) -> int:
        root = pathlib.Path(directory)
        if not root.is_dir():
            return 0
        added = 0
        for skill_md in root.rglob("SKILL.md"):
            try:
                head = skill_md.read_text(encoding="utf-8", errors="replace")[:2048]
            except OSError:
                continue
            name, desc = _parse_frontmatter(head, skill_md.parent.name)
            self._skills[name] = SkillMeta(name=name, description=desc, path=skill_md.resolve())
            added += 1
        return added

    def list(self) -> list[SkillMeta]:
        return list(self._skills.values())

    def get(self, name: str) -> SkillMeta | None:
        return self._skills.get(name)

    def load_body(self, name: str) -> dict[str, Any]:
        meta = self._skills.get(name)
        if meta is None:
            raise KeyError(f"Unknown skill: {name!r}")
        text = meta.path.read_text(encoding="utf-8", errors="replace")
        return {
            "source": "skill",
            "name": meta.name,
            "description": meta.description,
            "path": str(meta.path),
            "form": "snapshot",
            "supersedes_earlier": False,
            "sections": [{"name": f"skill:{meta.name}", "text": text}],
            "text": text,
            "framed_text": f"<system-reminder>\n## Skill: {meta.name}\n{text}\n</system-reminder>",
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
