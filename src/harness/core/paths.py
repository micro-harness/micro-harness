# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/core/paths.py - Single source of truth for ZeroHarness storage, config, skill, and data paths.

"""Single source of truth for ZeroHarness storage, config, skill, and data paths."""

from __future__ import annotations

import os
import pathlib

APP_DIR_NAME = ".zeroharness"
PROJECT_DATA_DIR_NAME = ".zeroharness_data"

SETTINGS_FILE_NAME = "settings.json"
UI_SETTINGS_FILE_NAME = "ui_settings.json"
MEMORY_DB_NAME = "memory.db"
ENV_FILE_NAME = ".env"

IGNORED_DATA_DIRS: frozenset[str] = frozenset(
    {
        PROJECT_DATA_DIR_NAME,
        APP_DIR_NAME,
    }
)


def default_storage_dir() -> pathlib.Path:
    """Return the canonical ZeroHarness user storage directory (~/.zeroharness)."""
    override = os.environ.get("ZEROHARNESS_HOME", "").strip()
    if override:
        return pathlib.Path(override).expanduser()
    return pathlib.Path.home() / APP_DIR_NAME


def default_env_path(storage_dir: pathlib.Path | None = None) -> pathlib.Path:
    """Return the canonical `.env` path inside the storage directory."""
    return (storage_dir or default_storage_dir()) / ENV_FILE_NAME


def ui_settings_path(storage_dir: pathlib.Path | None = None) -> pathlib.Path:
    """Return the canonical `ui_settings.json` path inside the storage directory."""
    return (storage_dir or default_storage_dir()) / UI_SETTINGS_FILE_NAME


def memory_db_path(storage_dir: pathlib.Path | None = None) -> pathlib.Path:
    """Return the canonical `memory.db` path inside the storage directory."""
    return (storage_dir or default_storage_dir()) / MEMORY_DB_NAME


def project_data_dir(workspace_root: pathlib.Path | None = None) -> pathlib.Path:
    """Return the project-local ZeroHarness data directory (.zeroharness_data)."""
    return (workspace_root or pathlib.Path.cwd()) / PROJECT_DATA_DIR_NAME


def worktrees_dir(workspace_root: pathlib.Path) -> pathlib.Path:
    """Return the project-local git worktrees directory."""
    return project_data_dir(workspace_root) / "worktrees"


def skill_search_dirs(
    *,
    workspace_root: pathlib.Path | None = None,
    storage_dir: pathlib.Path | None = None,
) -> list[pathlib.Path]:
    """Return all `.zeroharness` skill root directories to scan."""
    dirs: list[pathlib.Path] = []
    if workspace_root is not None:
        ws_skills = pathlib.Path(workspace_root) / APP_DIR_NAME / "skills"
        if ws_skills.is_dir():
            dirs.append(ws_skills)
    if storage_dir is not None:
        st = pathlib.Path(storage_dir)
        for sub in ("extensions", "skills"):
            cand = st / sub
            if cand.is_dir():
                dirs.append(cand)
    home_skills = default_storage_dir() / "skills"
    if home_skills.is_dir() and home_skills not in dirs:
        dirs.append(home_skills)
    return dirs


def output_style_dirs(workspace_root: pathlib.Path | str | None = None) -> list[tuple[pathlib.Path, str]]:
    """Return `(directory, scope)` pairs for `.zeroharness/output-styles/*.md`."""
    candidates: list[tuple[pathlib.Path, str]] = [
        (default_storage_dir() / "output-styles", "user"),
    ]
    if workspace_root is not None:
        candidates.append((pathlib.Path(workspace_root) / APP_DIR_NAME / "output-styles", "project"))
    return candidates


def settings_search_files(workspace_root: pathlib.Path | None = None) -> list[pathlib.Path]:
    """Return ordered `.zeroharness/settings.json` candidate paths."""
    files: list[pathlib.Path] = [
        default_storage_dir() / SETTINGS_FILE_NAME,
    ]
    if workspace_root is not None:
        ws = pathlib.Path(workspace_root).resolve()
        files.append(ws / APP_DIR_NAME / SETTINGS_FILE_NAME)
    return files
