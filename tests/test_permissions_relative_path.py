# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: tests/test_permissions_relative_path.py - Verify relative paths resolve against workspace_root, not CWD.

from __future__ import annotations

import pathlib

from harness.security.permissions import PermissionMode, PermissionPolicy


def test_workspace_write_resolves_relative_paths_against_workspace_root(tmp_path: pathlib.Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    other_cwd = tmp_path / "server_cwd"
    other_cwd.mkdir()
    ws = tmp_path / "target_workspace"
    ws.mkdir()
    monkeypatch.chdir(other_cwd)

    pol = PermissionPolicy(mode=PermissionMode.WORKSPACE_WRITE, workspace_root=ws)
    ok, reason = pol.check_access(access="write", paths=["stash/__init__.py"])
    assert ok is True, reason
    ok_outside, _ = pol.check_access(access="write", paths=["../outside.py"])
    assert ok_outside is False
