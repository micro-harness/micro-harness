# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/services/os_integration.py - Zero-dependency OS sleep prevention & terminal notifications.

"""Cross-platform sleep prevention (Windows `SetThreadExecutionState` / macOS `caffeinate`) and terminal notifier."""

from __future__ import annotations

import os
import subprocess
import sys


class SleepInhibitor:
    """Ref-counted idle-sleep inhibitor for long-running autonomous agent turns."""

    _ES_CONTINUOUS = 0x80000000
    _ES_SYSTEM_REQUIRED = 0x00000001

    def __init__(self) -> None:
        self._ref_count = 0
        self._proc: subprocess.Popen[bytes] | None = None

    @property
    def active(self) -> bool:
        return self._ref_count > 0

    def acquire(self) -> None:
        self._ref_count += 1
        if self._ref_count != 1:
            return
        if os.name == "nt":
            try:
                import ctypes

                ctypes.windll.kernel32.SetThreadExecutionState(self._ES_CONTINUOUS | self._ES_SYSTEM_REQUIRED)
            except Exception:
                pass
        elif sys.platform == "darwin":
            try:
                self._proc = subprocess.Popen(
                    ["caffeinate", "-i", "-t", "300"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            except Exception:
                self._proc = None

    def release(self) -> None:
        if self._ref_count > 0:
            self._ref_count -= 1
        if self._ref_count != 0:
            return
        if os.name == "nt":
            try:
                import ctypes

                ctypes.windll.kernel32.SetThreadExecutionState(self._ES_CONTINUOUS)
            except Exception:
                pass
        elif self._proc is not None:
            try:
                self._proc.kill()
            except Exception:
                pass
            self._proc = None


def format_terminal_notification(message: str, *, title: str = "Micro Harness", channel: str = "auto") -> str:
    """Return the ANSI escape sequence for terminal notification (`bell`, `iterm2`, `kitty`, `ghostty`, or `disabled`)."""
    if channel == "disabled":
        return ""
    safe_msg = "".join(ch if ord(ch) >= 32 else " " for ch in (message or ""))[:200]
    safe_title = "".join(ch if ord(ch) >= 32 and ch != ";" else " " for ch in (title or "Micro Harness"))[:80]
    term = os.environ.get("TERM_PROGRAM") or os.environ.get("TERM") or ""
    eff = channel
    if eff == "auto":
        if "iTerm" in term:
            eff = "iterm2"
        elif "kitty" in term:
            eff = "kitty"
        elif "ghostty" in term:
            eff = "ghostty"
        else:
            eff = "bell"
    if eff == "iterm2":
        return f"\x1b]9;{safe_title}: {safe_msg}\x07"
    if eff == "kitty":
        return f"\x1b]99;i=1:d=0:p=title;{safe_title}\x1b\\\x1b]99;i=1:d=1:p=body;{safe_msg}\x1b\\"
    if eff == "ghostty":
        return f"\x1b]777;notify;{safe_title};{safe_msg}\x07"
    return "\x07"
