# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/core/config.py - Declarative JSON/TOML config loader (zero dependencies via stdlib json/tomllib).

"""Declarative JSON/TOML config loader (zero dependencies via stdlib json/tomllib)."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import json
import pathlib
import tomllib
from typing import Any


@dataclass(slots=True)
class HarnessConfig:
    model: str = "mock:default"
    storage: str | None = None
    workspace_root: str | None = None
    permission_mode: str = "workspace-write"
    time_context: bool = False
    time_zone: str | None = None
    time_refresh_interval_ms: int = 600_000
    agent_instructions: bool = False
    agent_instructions_max_bytes: int = 65_536
    enable_todo: bool = True
    enable_coding_tools: bool = True
    enable_web_tools: bool = True
    enable_delegation: bool = True
    repeat_guard: bool = False
    mirage_enabled: bool = False
    spill_threshold_bytes: int = 16_384

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> HarnessConfig:
        valid = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
        return cls(**valid)


def load_config(path: str | pathlib.Path) -> HarnessConfig:
    """Load `HarnessConfig` from a `.json` or `.toml` file."""
    p = pathlib.Path(path)
    if p.suffix.lower() == ".toml":
        raw = tomllib.loads(p.read_text(encoding="utf-8"))
        section = raw.get("harness", raw)
        return HarnessConfig.from_dict(dict(section))
    data = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Config file must contain an object: {p}")
    return HarnessConfig.from_dict(data)


def save_config(config: HarnessConfig, path: str | pathlib.Path) -> pathlib.Path:
    """Persist `HarnessConfig` to a JSON file atomically."""
    p = pathlib.Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(config.to_dict(), indent=2), encoding="utf-8")
    tmp.replace(p)
    return p
