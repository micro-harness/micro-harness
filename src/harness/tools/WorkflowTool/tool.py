# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/tools/WorkflowTool/tool.py - WorkflowTool (`run_workflow`).

"""Declarative multi-step DAG workflow runner (`run_workflow`) with parallel wave execution."""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any

from ..base import ToolSpec


def make_workflow_tool(
    *,
    runtime: Any = None,
    session_id: str = "default",
) -> ToolSpec:
    async def run_workflow(steps: list[dict[str, Any]], name: str = "workflow") -> str:
        """Run a DAG of `{id, prompt, depends_on?, role?}` steps in parallel topological waves."""
        if not isinstance(steps, list) or not steps:
            return json.dumps({"ok": False, "error": "steps must be a non-empty list of {id, prompt} objects."})

        step_map: dict[str, dict[str, Any]] = {}
        for idx, raw in enumerate(steps[:20]):
            if not isinstance(raw, dict):
                continue
            sid = str(raw.get("id") or f"step_{idx + 1}").strip()
            prompt = str(raw.get("prompt") or "").strip()
            if not prompt:
                return json.dumps({"ok": False, "error": f"Step {sid!r} is missing a prompt."})
            deps = [str(d).strip() for d in (raw.get("depends_on") or []) if str(d).strip()]
            step_map[sid] = {
                "id": sid,
                "prompt": prompt,
                "depends_on": deps,
                "role": str(raw.get("role") or "general-purpose").strip(),
            }

        for sid, info in step_map.items():
            for dep in info["depends_on"]:
                if dep not in step_map:
                    return json.dumps({"ok": False, "error": f"Step {sid!r} depends on unknown step {dep!r}."})

        delegator = getattr(runtime, "_delegators", {}).get(session_id) if runtime is not None else None
        results: dict[str, dict[str, Any]] = {}
        remaining = set(step_map.keys())
        waves = 0
        t_start = time.monotonic()

        while remaining:
            ready = sorted(sid for sid in remaining if all(d in results for d in step_map[sid]["depends_on"]))
            if not ready:
                return json.dumps({"ok": False, "error": f"Cycle detected in workflow dependencies: {sorted(remaining)}"})
            waves += 1

            async def _exec_step(sid: str) -> tuple[str, dict[str, Any]]:
                info = step_map[sid]
                dep_ctx = ""
                if info["depends_on"]:
                    dep_lines = [f"[{d}]: {results[d]['output'][:1000]}" for d in info["depends_on"]]
                    dep_ctx = "Outputs from prerequisite steps:\n" + "\n".join(dep_lines) + "\n\n"
                full_prompt = dep_ctx + info["prompt"]
                t0 = time.monotonic()
                if delegator is not None:
                    h = await delegator.spawn(full_prompt, role=info["role"], label=f"{name}:{sid}")
                    if h._task is not None:
                        await h._task
                    return sid, {
                        "id": sid,
                        "status": h.status,
                        "output": h.output,
                        "error": h.error,
                        "duration_ms": int((time.monotonic() - t0) * 1000),
                    }
                return sid, {
                    "id": sid,
                    "status": "completed",
                    "output": f"(dry-run: no delegator attached) {info['prompt'][:200]}",
                    "error": "",
                    "duration_ms": int((time.monotonic() - t0) * 1000),
                }

            wave_out = await asyncio.gather(*(_exec_step(sid) for sid in ready))
            for sid, res in wave_out:
                results[sid] = res
                remaining.discard(sid)

        return json.dumps({
            "ok": all(r["status"] == "completed" for r in results.values()),
            "workflow": name,
            "waves": waves,
            "duration_ms": int((time.monotonic() - t_start) * 1000),
            "results": results,
        })

    return ToolSpec(
        name="run_workflow",
        fn=run_workflow,
        description="Execute a multi-step DAG workflow of `{id, prompt, depends_on?, role?}` tasks with parallel topological waves.",
        parameters={
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "Optional workflow name."},
                "steps": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "id": {"type": "string"},
                            "prompt": {"type": "string"},
                            "depends_on": {"type": "array", "items": {"type": "string"}},
                            "role": {"type": "string"},
                        },
                        "required": ["id", "prompt"],
                    },
                },
            },
            "required": ["steps"],
        },
        access="exec",
        defer_loading=True,
    )
