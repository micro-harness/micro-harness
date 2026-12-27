# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/core/credentials.py - Unified credential resolver.

"""Unified credential resolver.

Precedence (first non-empty wins):
1. Explicit caller override (`explicit`)
2. Process environment (`os.environ`)
3. Project `.env` (`cwd/.env`)
4. User home `.env` (`~/.zeroharness/.env`, with fallback to `~/.micro-harness/.env`)

Never mutates `os.environ` and never logs secret values.
"""

from __future__ import annotations

import os
import pathlib


def _read_dotenv(path: pathlib.Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    try:
        for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip()
            v = v.strip().strip('"').strip("'")
            if k and v:
                values[k] = v
    except OSError:
        pass
    return values


def resolve_credential(
    env_names: tuple[str, ...] | list[str] | str,
    *,
    explicit: str | None = None,
    project_root: pathlib.Path | None = None,
    user_home: pathlib.Path | None = None,
) -> str | None:
    """Resolve the first available secret matching `env_names`."""
    if explicit:
        return explicit

    names = (env_names,) if isinstance(env_names, str) else tuple(env_names)
    for name in names:
        val = os.environ.get(name)
        if val:
            return val

    proj_env = _read_dotenv((project_root or pathlib.Path.cwd()) / ".env")
    for name in names:
        val = proj_env.get(name)
        if val:
            return val

    home_candidates = (
        (user_home,)
        if user_home is not None
        else (pathlib.Path.home() / ".zeroharness", pathlib.Path.home() / ".micro-harness")
    )
    for home_dir in home_candidates:
        user_env = _read_dotenv(home_dir / ".env")
        for name in names:
            val = user_env.get(name)
            if val:
                return val

    return None
