# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/extensibility/hot_reload.py - Zero-dependency hot-reload & live plugin loader for `micro-harness`.

"""Zero-dependency hot-reload & live plugin loader for `micro-harness`.

Enables live updates WITHOUT restarting the server:
1. `SOUL.md` and `personality.yaml`: re-read automatically when `mtime_ns` changes.
2. `harness.core.prompts`: reloaded via `importlib.reload` when `prompts.py` changes.
3. Drop-in Python feature plugins under `<plugins_dir>/*.py`:
   Each plugin defines `register(runtime)` (optionally returning a disposer `() -> None`).
   On edit, the previous disposer runs cleanly before the new version loads.
   Syntax/runtime errors are captured without crashing the server.

Uses cheap `os.stat().st_mtime_ns` checks (O(1) per file, zero background threads).
"""

from __future__ import annotations

from collections.abc import Callable
import importlib
import importlib.util
import pathlib
from typing import Any

from ..tools.base import ToolSpec, tool as make_tool


class HotReloader:
    """Watches soul/persona/prompt files and hot-swappable Python plugin modules."""

    def __init__(
        self,
        *,
        plugins_dir: str | pathlib.Path | None = None,
        watch_dirs: tuple[pathlib.Path, ...] = (),
    ) -> None:
        self.plugins_dir = pathlib.Path(plugins_dir) if plugins_dir else None
        self.watch_dirs = (*watch_dirs, pathlib.Path.cwd(), pathlib.Path(__file__).resolve().parents[3])
        self._mtimes: dict[pathlib.Path, int] = {}
        self._plugin_disposers: dict[str, Callable[[], None]] = {}
        self._plugin_mtimes: dict[str, int] = {}
        self.last_errors: dict[str, str] = {}
        self.active_plugins: list[str] = []

    def _find_file(self, filename: str) -> pathlib.Path | None:
        for d in self.watch_dirs:
            p = d / filename
            if p.is_file():
                return p
        return None

    def _stat_mtime(self, path: pathlib.Path) -> int:
        try:
            return path.stat().st_mtime_ns
        except OSError:
            return 0

    def check_and_reload(
        self,
        runtime: Any,
        *,
        force: bool = False,
        on_instructions_changed: Callable[[str], None] | None = None,
    ) -> dict[str, Any]:
        """Check watched files & plugins; reload only what changed (or everything if `force=True`)."""
        reloaded: list[str] = []
        errors: dict[str, str] = {}

        # 1. Check any modified `harness/**/*.py` module (not only prompts.py) plus SOUL.md / personality.yaml
        import sys

        pkg_root = pathlib.Path(__file__).resolve().parents[1]
        for py_mod in sorted(pkg_root.rglob("*.py")):
            if py_mod.name == "__init__.py" or py_mod.name == "hot_reload.py":
                continue
            mt = self._stat_mtime(py_mod)
            prev = self._mtimes.get(py_mod)
            if prev is None:
                self._mtimes[py_mod] = mt
                continue
            if mt != prev:
                self._mtimes[py_mod] = mt
                rel = py_mod.relative_to(pkg_root).with_suffix("")
                dotted = "harness." + ".".join(rel.parts)
                mod = sys.modules.get(dotted)
                if mod is not None and getattr(mod, "__name__", None) == dotted:
                    try:
                        importlib.reload(mod)
                        reloaded.append(dotted)
                        if dotted in ("harness.core.prompts", "harness.context.prompts"):
                            identity_changed = True
                    except Exception as exc:
                        errors[dotted] = f"{type(exc).__name__}: {exc}"

        prompts_file = pkg_root / "context" / "prompts.py"
        soul_file = self._find_file("SOUL.md")
        persona_file = self._find_file("personality.yaml")
        identity_changed = force or ("harness.context.prompts" in reloaded) or ("harness.core.prompts" in reloaded)

        for label, fp in (("prompts.py", prompts_file), ("SOUL.md", soul_file), ("personality.yaml", persona_file)):
            if fp is None or not fp.is_file():
                continue
            mt = self._stat_mtime(fp)
            prev = self._mtimes.get(fp)
            if force or prev is None or mt != prev:
                self._mtimes[fp] = mt
                if prev is not None or force:
                    reloaded.append(label)
                    identity_changed = True
                if label == "prompts.py" and (prev is not None or force):
                    try:
                        from ..context import prompts as prompts_mod

                        importlib.reload(prompts_mod)
                    except Exception as exc:
                        errors["prompts.py"] = str(exc)

        if identity_changed and on_instructions_changed is not None:
            try:
                from ..context import prompts as prompts_mod
                from ..context.soul import compose_system_prompt, load_soul

                profile = load_soul(
                    soul_path=soul_file,
                    personality_path=persona_file,
                    search_dirs=self.watch_dirs,
                )
                composed = compose_system_prompt(prompts_mod.DEFAULT_SYSTEM_PROMPT, profile)
                on_instructions_changed(composed)
            except Exception as exc:
                errors["identity"] = str(exc)

        # 2. Hot-load / reload / unload drop-in Python plugins
        if self.plugins_dir is not None and self.plugins_dir.is_dir():
            seen_names: set[str] = set()
            for py_file in sorted(self.plugins_dir.glob("*.py")):
                if py_file.name.startswith("_"):
                    continue
                pname = py_file.stem
                seen_names.add(pname)
                mt = self._stat_mtime(py_file)
                if not force and self._plugin_mtimes.get(pname) == mt:
                    continue
                # Dispose previous version before loading new code
                old_dispose = self._plugin_disposers.pop(pname, None)
                if old_dispose is not None:
                    try:
                        old_dispose()
                    except Exception:
                        pass
                try:
                    mod_name = f"micro_harness_hot_{pname}"
                    spec = importlib.util.spec_from_file_location(mod_name, py_file)
                    if spec is None or spec.loader is None:
                        raise RuntimeError(f"Could not create module spec for {py_file}")
                    mod = importlib.util.module_from_spec(spec)
                    spec.loader.exec_module(mod)
                    reg_fn = getattr(mod, "register", None)
                    if not callable(reg_fn):
                        raise AttributeError(f"Plugin {py_file.name} must define register(runtime)")
                    disposer = reg_fn(runtime)
                    if callable(disposer):
                        self._plugin_disposers[pname] = disposer
                    self._plugin_mtimes[pname] = mt
                    reloaded.append(f"plugin:{pname}")
                except Exception as exc:
                    errors[f"plugin:{pname}"] = f"{type(exc).__name__}: {exc}"

            # Unload deleted plugins cleanly
            for removed in [n for n in list(self._plugin_mtimes.keys()) if n not in seen_names]:
                old_dispose = self._plugin_disposers.pop(removed, None)
                if old_dispose is not None:
                    try:
                        old_dispose()
                    except Exception:
                        pass
                self._plugin_mtimes.pop(removed, None)
                reloaded.append(f"plugin:{removed}:unloaded")

            self.active_plugins = sorted(self._plugin_mtimes.keys())

        self.last_errors = errors
        return {
            "ok": len(errors) == 0,
            "reloaded": reloaded,
            "plugins": list(self.active_plugins),
            "errors": errors,
        }

    def status(self) -> dict[str, Any]:
        return {
            "plugins_dir": str(self.plugins_dir) if self.plugins_dir else "",
            "plugins": list(self.active_plugins),
            "watched_files": [str(p) for p in self._mtimes.keys()],
            "last_errors": dict(self.last_errors),
        }

    def make_tool(
        self,
        runtime: Any,
        *,
        on_instructions_changed: Callable[[str], None] | None = None,
    ) -> ToolSpec:
        """Expose `reload_runtime()` tool so the agent can self-reload after edits."""
        import json

        reloader = self

        @make_tool
        def reload_runtime(force: bool = True) -> str:
            """Hot-reload SOUL.md, personality.yaml, prompts.py, and all drop-in hot plugins without restarting the server."""
            result = reloader.check_and_reload(
                runtime,
                force=force,
                on_instructions_changed=on_instructions_changed,
            )
            return json.dumps(result)

        return reload_runtime
