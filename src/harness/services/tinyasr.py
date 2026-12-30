# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/services/tinyasr.py - TinyASR installation status and release update check.

from __future__ import annotations

import json
import pathlib
import shutil
import time
import urllib.request

_TINYASR_TAG_CACHE: tuple[float, str] = (0.0, "")


def is_tinyasr_installed() -> bool:
    """Return True when the tinyasr CLI binary or cached model pack is present."""
    tinyasr_dir = pathlib.Path.home() / ".cache" / "watch" / "tinyasr"
    return bool(
        shutil.which("tinyasr-cli")
        or shutil.which("tinyasr")
        or (tinyasr_dir.is_dir() and any(tinyasr_dir.rglob("*.tzf")))
        or (tinyasr_dir.is_dir() and any(tinyasr_dir.rglob("tinyasr*")))
    )


def check_tinyasr_update() -> tuple[bool, str]:
    """Return (update_available, latest_tag) for tinyasr-v* releases, cached for 5 minutes."""
    global _TINYASR_TAG_CACHE

    now = time.monotonic()
    cached_ts, cached_tag = _TINYASR_TAG_CACHE
    if now - cached_ts < 300.0 and cached_tag:
        latest_tag = cached_tag
    else:
        latest_tag = ""
        try:
            req = urllib.request.Request(
                "https://api.github.com/repos/zeroharness-ai/zeroharness/releases?per_page=10",
                headers={"User-Agent": "zeroharness-settings/1.0", "Accept": "application/vnd.github+json"},
            )
            with urllib.request.urlopen(req, timeout=2.5) as resp:
                releases = json.loads(resp.read().decode("utf-8", errors="replace"))
            if isinstance(releases, list):
                for rel in releases:
                    tag = str(rel.get("tag_name") or "").strip()
                    if tag.startswith("tinyasr-v") and not rel.get("draft"):
                        latest_tag = tag
                        break
        except Exception:
            latest_tag = cached_tag
        _TINYASR_TAG_CACHE = (now, latest_tag)

    if not latest_tag:
        return False, ""

    tag_file = pathlib.Path.home() / ".cache" / "watch" / "tinyasr" / "bin" / ".release_tag"
    installed_tag = ""
    if tag_file.is_file():
        try:
            installed_tag = tag_file.read_text(encoding="utf-8").strip()
        except OSError:
            installed_tag = ""
    if not installed_tag:
        installed_tag = "tinyasr-v0.1.0"
    return (installed_tag != latest_tag), latest_tag
