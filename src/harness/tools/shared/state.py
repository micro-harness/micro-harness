# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/tools/shared/state.py - Shared in-memory state mirrors for TaskTools, TeamTools, and SendMessageTool.

"""Shared state mirrors backed by disk storage when `runtime._storage_path` is set."""

from __future__ import annotations

from typing import Any

_TASKS: dict[str, dict[str, Any]] = {}
_TEAMS: dict[str, dict[str, Any]] = {}
_MAILBOX: dict[str, list[dict[str, Any]]] = {}
_IMAGE_EXTS = frozenset({".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg"})
