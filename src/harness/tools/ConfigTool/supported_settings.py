# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/tools/ConfigTool/supported_settings.py - Supported runtime configuration keys.

"""Whitelist of runtime configuration keys supported by `config_manage`."""

from __future__ import annotations

SUPPORTED_BOOL_SETTINGS: frozenset[str] = frozenset({
    "verbose",
    "autoCompactEnabled",
    "autoMemoryEnabled",
    "autoDreamEnabled",
    "fileCheckpointingEnabled",
    "showTurnDuration",
    "todoFeatureEnabled",
    "alwaysThinkingEnabled",
})

SUPPORTED_ENUM_SETTINGS: dict[str, tuple[str, ...]] = {
    "thinking_depth": ("off", "low", "medium", "high", "xhigh", "max"),
    "outputStyle": ("default", "concise", "explanatory"),
    "editorMode": ("default", "vim"),
    "theme": ("dark", "light", "auto"),
}
