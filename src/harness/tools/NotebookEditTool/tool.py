# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/tools/NotebookEditTool/tool.py - NotebookEditTool (`notebook_edit`).

"""Jupyter notebook (`.ipynb`) cell replace/insert/delete tool (`notebook_edit`)."""

from __future__ import annotations

import json
import pathlib
import uuid
from typing import Any

from ..base import ToolSpec


def make_notebook_edit_tool(workspace_root: pathlib.Path) -> ToolSpec:
    root = workspace_root.resolve()

    def notebook_edit(
        notebook_path: str,
        new_source: str,
        cell_id: str = "",
        cell_index: int | None = None,
        edit_mode: str = "replace",
        cell_type: str = "",
    ) -> str:
        """Edit, insert, or delete a cell in a `.ipynb` Jupyter notebook (by `cell_id` or `cell_index`)."""
        cand = pathlib.Path(notebook_path)
        fpath = cand.resolve() if cand.is_absolute() else (root / cand).resolve()
        if not fpath.is_file():
            return f"ERROR: Notebook not found: {notebook_path}"
        if fpath.suffix.lower() != ".ipynb":
            return f"ERROR: File must be a Jupyter notebook (.ipynb): {notebook_path}"
        data = json.loads(fpath.read_text(encoding="utf-8"))
        cells = data.get("cells")
        if not isinstance(cells, list):
            return "ERROR: Invalid .ipynb structure (missing cells list)."
        mode = (edit_mode or "replace").strip().lower()
        if mode not in ("replace", "insert", "delete"):
            return f"ERROR: Unknown edit_mode: {edit_mode!r} (use replace | insert | delete)"

        target_idx: int | None = None
        if cell_id and cell_id.strip():
            cid = cell_id.strip()
            for i, c in enumerate(cells):
                if isinstance(c, dict) and str(c.get("id") or "") == cid:
                    target_idx = i
                    break
            if target_idx is None:
                if cid.isdigit() and int(cid) < len(cells):
                    target_idx = int(cid)
                else:
                    return f"ERROR: Cell with ID {cid!r} not found in notebook."
        elif cell_index is not None:
            target_idx = int(cell_index)

        if mode == "insert":
            ctype = (cell_type or "").strip().lower()
            if ctype not in ("code", "markdown"):
                return "ERROR: cell_type ('code' or 'markdown') is required when edit_mode='insert'."
            new_id_val = uuid.uuid4().hex[:8]
            new_cell: dict[str, Any] = {
                "id": new_id_val,
                "cell_type": ctype,
                "metadata": {},
                "source": new_source.splitlines(keepends=True),
            }
            if ctype == "code":
                new_cell["execution_count"] = None
                new_cell["outputs"] = []
            insert_at = 0 if target_idx is None else max(0, min(target_idx + (1 if cell_id else 0), len(cells)))
            cells.insert(insert_at, new_cell)
            fpath.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
            return f"Inserted cell {new_id_val} ({ctype}) at index {insert_at} in {fpath}"

        if target_idx is None or target_idx < 0 or target_idx >= len(cells):
            return f"ERROR: cell target out of range (cells={len(cells)})."
        resolved_id = str(cells[target_idx].get("id") or target_idx)
        if mode == "delete":
            cells.pop(target_idx)
            fpath.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
            return f"Deleted cell {resolved_id}"

        cells[target_idx]["source"] = new_source.splitlines(keepends=True)
        if cell_type and cell_type.strip().lower() in ("code", "markdown"):
            cells[target_idx]["cell_type"] = cell_type.strip().lower()
        fpath.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
        return f"Updated cell {resolved_id} in {fpath}"

    return ToolSpec(
        name="notebook_edit",
        fn=notebook_edit,
        description="Replace, insert, or delete a cell in a `.ipynb` Jupyter notebook (by `cell_id` or `cell_index`).",
        parameters={
            "type": "object",
            "properties": {
                "notebook_path": {"type": "string"},
                "cell_id": {"type": "string", "description": "Target cell ID (for insert, inserts after this cell or at start if omitted)."},
                "cell_index": {"type": "integer", "description": "Optional 0-based cell index fallback."},
                "new_source": {"type": "string"},
                "edit_mode": {"type": "string", "enum": ["replace", "insert", "delete"]},
                "cell_type": {"type": "string", "enum": ["code", "markdown"]},
            },
            "required": ["notebook_path", "new_source"],
        },
        access="write",
        defer_loading=True,
    )
