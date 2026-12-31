# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/builtin_skills/connector/scripts/register_connector.py - Register an on-demand connector in ZeroHarness catalog.

"""Register an on-demand connector in `~/.zeroharness/connectors.json` and `extensions.json`."""

from __future__ import annotations

import argparse
import json
import pathlib
import py_compile
import sys


def main() -> int:
    parser = argparse.ArgumentParser(description="Register a ZeroHarness connector from a JSON spec.")
    parser.add_argument("--spec-json", required=True, help="Path to connector spec JSON file.")
    parser.add_argument("--storage", default="", help="Optional ZeroHarness storage directory.")
    args = parser.parse_args()

    spec_path = pathlib.Path(args.spec_json).expanduser().resolve()
    if not spec_path.is_file():
        print(f"ERROR: Spec file not found: {spec_path}", file=sys.stderr)
        return 1

    try:
        spec = json.loads(spec_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        print(f"ERROR: Invalid JSON in {spec_path}: {exc}", file=sys.stderr)
        return 1

    cid = str(spec.get("id") or "").strip()
    cname = str(spec.get("name") or cid).strip()
    if not cid:
        print("ERROR: 'id' is required in spec.json.", file=sys.stderr)
        return 1

    transport = str(spec.get("transport") or "").strip().lower()
    raw_cmd = str(spec.get("command") or "").strip()
    raw_url = str(spec.get("url") or "").strip()
    raw_args = [
        str(pathlib.Path(a).expanduser().resolve()) if str(a).startswith("~") else str(a)
        for a in (spec.get("args") or [])
    ]

    if transport == "stdio" or (not transport and raw_cmd):
        if not raw_cmd:
            print("ERROR: 'command' is required for stdio transport.", file=sys.stderr)
            return 1
        if raw_cmd in ("python", "python3"):
            raw_cmd = sys.executable
        for a in raw_args:
            if a.endswith(".py"):
                py_path = pathlib.Path(a)
                if not py_path.is_file():
                    print(f"ERROR: MCP server script not found: {py_path}", file=sys.stderr)
                    return 1
                try:
                    py_compile.compile(str(py_path), doraise=True)
                except py_compile.PyCompileError as exc:
                    print(f"ERROR: Syntax error in {py_path}: {exc}", file=sys.stderr)
                    return 1
    elif transport in ("http", "sse"):
        if not raw_url.startswith(("http://", "https://")):
            print(f"ERROR: Valid http(s) 'url' is required for {transport} transport.", file=sys.stderr)
            return 1

    # Ensure harness package is importable
    repo_src = pathlib.Path(__file__).resolve().parents[4]
    if str(repo_src) not in sys.path:
        sys.path.insert(0, str(repo_src))

    from harness.core.paths import default_storage_dir
    from harness.extensibility.connectors import ConnectorStore
    from harness.extensibility.extensions import ExtensionManager

    storage_dir = pathlib.Path(args.storage).expanduser() if args.storage else default_storage_dir()
    store = ConnectorStore(storage_dir=storage_dir)
    ext = ExtensionManager(storage_dir)

    rec = store.connect(
        connector_id=cid,
        name=cname,
        url=raw_url,
        vendor=str(spec.get("vendor") or "Custom connector"),
        account_label=str(spec.get("account_label") or ""),
        env_key=str(spec.get("env_key") or ""),
        tagline=str(spec.get("tagline") or ""),
        description=str(spec.get("description") or ""),
        logo_url=str(spec.get("logo_url") or ""),
        try_prompts=spec.get("try_prompts"),
        read_only_tools=spec.get("read_only_tools"),
        write_delete_tools=spec.get("write_delete_tools"),
        transport=transport,
        command=raw_cmd,
        args=raw_args,
        extensions=ext,
    )
    print(json.dumps({"ok": True, "id": rec["id"], "name": rec["name"], "status": rec["status"]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
