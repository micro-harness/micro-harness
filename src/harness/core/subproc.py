# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/core/subproc.py - Windows console-window suppression helpers.

"""Subprocess helpers that prevent blank console windows from popping up on Windows."""

from __future__ import annotations

import os
import subprocess
from typing import Any

# On Windows, when the parent process has no attached console (e.g. after an
# auto-restart or when launched detached), spawning any console child
# (python.exe, rg.exe, bash.exe, git.exe, powershell.exe, node.exe, etc.)
# without CREATE_NO_WINDOW causes Windows to allocate a visible blank Terminal
# window for the lifetime of that child process.
NO_WINDOW_FLAG: int = (
    getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
)


def win_no_window_kwargs(extra_flags: int = 0) -> dict[str, Any]:
    """Return subprocess kwargs that suppress console popups on Windows.

    Safe to splat (``**win_no_window_kwargs()``) into ``subprocess.run``,
    ``subprocess.Popen``, ``asyncio.create_subprocess_exec``, and
    ``asyncio.create_subprocess_shell`` on all platforms (returns ``{}`` on
    POSIX).

    Never combine ``DETACHED_PROCESS`` with ``CREATE_NO_WINDOW`` in Win32
    ``CreateProcess``; pass ``extra_flags`` such as
    ``subprocess.CREATE_NEW_PROCESS_GROUP`` when needed.
    """
    if os.name != "nt":
        return {}
    flags = NO_WINDOW_FLAG | extra_flags
    return {"creationflags": flags} if flags else {}
