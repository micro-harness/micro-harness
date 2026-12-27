# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/context/soul.py - Zero-dependency loader for `SOUL.md` and `personality.yaml`.

"""Zero-dependency loader for `SOUL.md` and `personality.yaml`.

Keeps agent identity and voice cleanly separated from operational system prompts.
Every agent spawned by the swarm inherits the core identity and can apply a
role-specific personality overlay (coding, research, security, analyst, etc.).
"""

from __future__ import annotations

from dataclasses import dataclass, field
import pathlib
from typing import Any


def _coerce_scalar(raw: str) -> Any:
    val = raw.strip()
    if not val:
        return ""
    if (val.startswith('"') and val.endswith('"')) or (val.startswith("'") and val.endswith("'")):
        return val[1:-1]
    low = val.lower()
    if low == "true":
        return True
    if low == "false":
        return False
    if low in ("null", "~"):
        return None
    try:
        return int(val)
    except ValueError:
        pass
    try:
        return float(val)
    except ValueError:
        pass
    return val


def parse_simple_yaml(text: str) -> dict[str, Any]:
    """Parse nested mapping YAML (no PyYAML dependency)."""
    root: dict[str, Any] = {}
    stack: list[tuple[int, dict[str, Any]]] = [(-1, root)]

    for raw_line in text.splitlines():
        if not raw_line.strip() or raw_line.lstrip().startswith("#"):
            continue
        indent = len(raw_line) - len(raw_line.lstrip(" "))
        line = raw_line.strip()
        if ":" not in line:
            continue
        key, rest = line.split(":", 1)
        key = key.strip()
        rest = rest.strip()

        while len(stack) > 1 and indent <= stack[-1][0]:
            stack.pop()
        current = stack[-1][1]

        if rest == "":
            child: dict[str, Any] = {}
            current[key] = child
            stack.append((indent, child))
        else:
            current[key] = _coerce_scalar(rest)

    return root


@dataclass(slots=True)
class SoulProfile:
    soul_text: str = ""
    personality: dict[str, Any] = field(default_factory=dict)
    communication: dict[str, Any] = field(default_factory=dict)
    role_overlays: dict[str, dict[str, Any]] = field(default_factory=dict)

    def overlay_for(self, role: str | None) -> dict[str, Any]:
        if not role:
            return {}
        key = role.strip().lower()
        if key in self.role_overlays:
            return self.role_overlays[key]
        # Substring match so e.g. "code-inspector" or "coding-agent" inherits "coding"
        for name, cfg in self.role_overlays.items():
            if name in key or (name == "coding" and "code" in key):
                return cfg
        return {}


def load_soul(
    *,
    soul_path: str | pathlib.Path | None = None,
    personality_path: str | pathlib.Path | None = None,
    search_dirs: tuple[pathlib.Path, ...] = (),
) -> SoulProfile | None:
    """Load `SOUL.md` and `personality.yaml` if present."""
    dirs = (*search_dirs, pathlib.Path.cwd(), pathlib.Path(__file__).resolve().parents[3])

    def _find(explicit: str | pathlib.Path | None, filename: str) -> pathlib.Path | None:
        if explicit is not None:
            p = pathlib.Path(explicit)
            return p if p.is_file() else None
        for d in dirs:
            candidate = d / filename
            if candidate.is_file():
                return candidate
        return None

    sp = _find(soul_path, "SOUL.md")
    pp = _find(personality_path, "personality.yaml")
    if sp is None and pp is None:
        return None

    soul_text = sp.read_text(encoding="utf-8").strip() if sp is not None else ""
    parsed: dict[str, Any] = {}
    if pp is not None:
        parsed = parse_simple_yaml(pp.read_text(encoding="utf-8"))

    p_root = parsed.get("personality", parsed) if isinstance(parsed.get("personality"), dict) else {}
    communication = p_root.get("communication", {}) if isinstance(p_root.get("communication"), dict) else {}
    roles = p_root.get("roles", {}) if isinstance(p_root.get("roles"), dict) else {}
    traits = {k: v for k, v in p_root.items() if k not in ("communication", "roles")}
    return SoulProfile(
        soul_text=soul_text,
        personality=traits,
        communication=communication,
        role_overlays={str(k).lower(): v for k, v in roles.items() if isinstance(v, dict)},
    )


def render_soul_block(profile: SoulProfile, *, role: str | None = None) -> str:
    """Render identity + personality (+ optional role overlay) as a clean prompt block."""
    parts: list[str] = []
    if profile.soul_text:
        parts.append(profile.soul_text)

    if profile.personality or profile.communication:
        lines = ["## Active Personality Config"]
        for k, v in profile.personality.items():
            lines.append(f"- {k}: {v}")
        if profile.communication:
            comm = ", ".join(f"{k}={v}" for k, v in profile.communication.items())
            lines.append(f"- communication: {comm}")
        parts.append("\n".join(lines))

    overlay = profile.overlay_for(role)
    if overlay:
        lines = [f"## Role Personality Overlay ({role})"]
        for k, v in overlay.items():
            lines.append(f"- {k}: {v}")
        parts.append("\n".join(lines))

    return "\n\n".join(parts).strip()


def compose_system_prompt(base_prompt: str, profile: SoulProfile | None, *, role: str | None = None) -> str:
    """Combine operational system prompt with optional decoupled soul/personality layer."""
    if profile is None:
        return base_prompt
    soul_block = render_soul_block(profile, role=role)
    if not soul_block:
        return base_prompt
    return f"{base_prompt.rstrip()}\n\n{soul_block}"
