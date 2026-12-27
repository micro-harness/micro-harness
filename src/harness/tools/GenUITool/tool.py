# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/tools/genui.py - Toggleable generative FlowGraph UI tool (`ui.present` events).

"""Toggleable generative UI (`FlowGraph`) tool for `microharness`.

When enabled (`Runtime(..., enable_genui=True)` or toggled live via
`POST /settings` with `{"genui_enabled": true}`), exposes the
`present_flow_graph` tool. The tool validates a structured node/edge graph spec
compatible with `@assistant-ui/react`'s `<FlowGraph />` component and emits a
durable `ui.present` StreamEvent over SSE.

Zero external dependencies (`stdlib` only).
"""

from __future__ import annotations

import json
from typing import Any

from ...core.events import EventBus
from ...core.types import StreamEvent
from ..base import ToolSpec

_VALID_LAYOUTS = ("vertical", "horizontal")
_VALID_STATUSES = ("done", "active", "pending")


def validate_flow_graph(
    *,
    title: str,
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]] | None = None,
    layout: str = "vertical",
) -> dict[str, Any]:
    """Validate and normalize a FlowGraph spec for Web UI and TUI renderers."""
    lay = str(layout or "vertical").lower()
    if lay not in _VALID_LAYOUTS:
        raise ValueError(f"layout must be one of {_VALID_LAYOUTS}, got {layout!r}")
    if not isinstance(nodes, list) or len(nodes) == 0:
        raise ValueError("nodes must be a non-empty list")

    norm_nodes: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for i, raw in enumerate(nodes):
        if not isinstance(raw, dict):
            raise ValueError(f"nodes[{i}] must be an object")
        nid = str(raw.get("id") or "").strip()
        label = str(raw.get("label") or raw.get("title") or "").strip()
        if not nid or not label:
            raise ValueError(f"nodes[{i}] requires non-empty 'id' and 'label'")
        if nid in seen_ids:
            raise ValueError(f"duplicate node id: {nid!r}")
        seen_ids.add(nid)
        status = str(raw.get("status") or "pending").lower()
        if status not in _VALID_STATUSES:
            status = "pending"
        node: dict[str, Any] = {"id": nid, "label": label, "status": status}
        if raw.get("subtitle"):
            node["subtitle"] = str(raw["subtitle"])
        if raw.get("description"):
            node["description"] = str(raw["description"])
        if raw.get("row") is not None:
            node["row"] = int(raw["row"])
        if raw.get("group"):
            node["group"] = str(raw["group"])
        norm_nodes.append(node)

    norm_edges: list[dict[str, Any]] = []
    for i, raw in enumerate(edges or []):
        if not isinstance(raw, dict):
            raise ValueError(f"edges[{i}] must be an object")
        src = str(raw.get("from") or raw.get("source") or "").strip()
        dst = str(raw.get("to") or raw.get("target") or "").strip()
        if src not in seen_ids or dst not in seen_ids:
            raise ValueError(f"edges[{i}] references unknown node(s): {src!r} -> {dst!r}")
        edge: dict[str, Any] = {"from": src, "to": dst}
        if raw.get("label"):
            edge["label"] = str(raw["label"])
        norm_edges.append(edge)

    return {
        "component": "FlowGraph",
        "title": str(title or "Architecture Graph").strip(),
        "layout": lay,
        "nodes": norm_nodes,
        "edges": norm_edges,
    }


def render_flow_graph_ascii(spec: dict[str, Any]) -> str:
    """Render a compact Unicode box diagram for terminal / TUI display."""
    nodes = spec.get("nodes") or []
    edges = spec.get("edges") or []
    title = str(spec.get("title") or "FlowGraph")
    lines = [title]

    # Group by explicit row if provided, otherwise one node per row
    rows_map: dict[int, list[dict[str, Any]]] = {}
    for idx, n in enumerate(nodes):
        r = int(n["row"]) if isinstance(n.get("row"), int) else idx + 1
        rows_map.setdefault(r, []).append(n)

    sorted_rows = sorted(rows_map.items())
    for r_i, (_, r_nodes) in enumerate(sorted_rows):
        boxes: list[list[str]] = []
        for n in r_nodes:
            mark = {"done": "[x]", "active": "[~]", "pending": "[ ]"}.get(str(n.get("status", "pending")), "[ ]")
            lbl = f"{mark} {n.get('label', n.get('id', ''))}"
            sub = str(n.get("subtitle") or "")
            w = max(len(lbl), len(sub), 8) + 2
            top = f"╭{'─' * w}╮"
            mid = f"│ {lbl.ljust(w - 2)} │"
            bot = f"╰{'─' * w}╯"
            if sub:
                boxes.append([top, mid, f"│ {sub.ljust(w - 2)} │", bot])
            else:
                boxes.append([top, mid, bot])
        max_h = max(len(b) for b in boxes)
        for line_i in range(max_h):
            parts = []
            for b in boxes:
                pad_w = len(b[0])
                parts.append(b[line_i] if line_i < len(b) else " " * pad_w)
            lines.append("  ".join(parts))
        if r_i < len(sorted_rows) - 1:
            lines.append("    │")
            lines.append("    ▼")

    if edges:
        edge_summary = ", ".join(f"{e['from']} -> {e['to']}" for e in edges[:8])
        if len(edges) > 8:
            edge_summary += f" (+{len(edges) - 8} more)"
        lines.append(f"Edges: {edge_summary}")
    return "\n".join(lines)


def make_genui_tools(
    *,
    event_bus: EventBus | None = None,
    run_id: str = "",
    agent_id: str = "",
    session_id: str = "",
) -> tuple[ToolSpec, ...]:
    """Create the `present_flow_graph` ToolSpec (`access='read'`)."""

    async def present_flow_graph(
        title: str,
        nodes_json: str,
        edges_json: str = "[]",
        layout: str = "vertical",
    ) -> str:
        """Emit an interactive FlowGraph architecture diagram (`ui.present`) for Web UI and TUI clients."""
        nodes = json.loads(nodes_json) if isinstance(nodes_json, str) else nodes_json
        edges = json.loads(edges_json) if isinstance(edges_json, str) else edges_json
        spec = validate_flow_graph(title=title, nodes=nodes, edges=edges, layout=layout)
        if event_bus is not None:
            await event_bus.emit(
                StreamEvent(
                    type="ui.present",
                    run_id=run_id,
                    agent_id=agent_id,
                    session_id=session_id,
                    data=spec,
                    durable=True,
                )
            )
        return json.dumps(spec)

    spec = ToolSpec(
        name="present_flow_graph",
        fn=present_flow_graph,
        description=(
            "Present an interactive FlowGraph architecture diagram to the user via `ui.present`. "
            "Pass `nodes_json` as a JSON array of {id, label, subtitle?, description?, status?, row?, group?} "
            "and `edges_json` as a JSON array of {from, to, label?}. Compatible with @assistant-ui/react FlowGraph."
        ),
        parameters={
            "type": "object",
            "properties": {
                "title": {"type": "string", "description": "Diagram title"},
                "nodes_json": {"type": "string", "description": "JSON array of node objects"},
                "edges_json": {"type": "string", "description": "JSON array of edge objects", "default": "[]"},
                "layout": {"type": "string", "enum": ["vertical", "horizontal"], "default": "vertical"},
            },
            "required": ["title", "nodes_json"],
        },
        access="read",
    )
    return (spec,)
