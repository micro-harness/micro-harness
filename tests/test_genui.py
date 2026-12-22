# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: tests/test_genui.py - Tests for toggleable FlowGraph generative UI tool.

from __future__ import annotations

import asyncio
import json
import pathlib

import pytest

from harness import Agent, Runtime
from harness.core.types import ToolCall
from harness.providers.base import ModelResponse
from harness.providers.mock import MockProvider
from harness.tools.genui import render_flow_graph_ascii, validate_flow_graph


def test_validate_flow_graph_and_ascii_render() -> None:
    spec = validate_flow_graph(
        title="System Architecture",
        nodes=[
            {"id": "dev-app", "label": "Developer Application", "row": 1, "status": "done"},
            {"id": "runtime", "label": "Universal Agent Runtime", "row": 2, "status": "active"},
            {"id": "models", "label": "Models", "subtitle": "225 providers", "row": 3},
            {"id": "storage", "label": "Storage", "subtitle": "SQLite WAL", "row": 3},
        ],
        edges=[
            {"from": "dev-app", "to": "runtime"},
            {"from": "runtime", "to": "models"},
            {"from": "runtime", "to": "storage"},
        ],
        layout="vertical",
    )
    assert spec["component"] == "FlowGraph"
    assert spec["layout"] == "vertical"
    ascii_box = render_flow_graph_ascii(spec)
    assert "Developer Application" in ascii_box
    assert "Universal Agent Runtime" in ascii_box
    assert "▼" in ascii_box

    with pytest.raises(ValueError, match="unknown node"):
        validate_flow_graph(
            title="Bad",
            nodes=[{"id": "a", "label": "A"}],
            edges=[{"from": "a", "to": "missing"}],
        )


def test_genui_is_toggleable_and_emits_durable_ui_present(tmp_path: pathlib.Path) -> None:
    seen_tools_off: set[str] = set()
    seen_tools_on: set[str] = set()
    ui_events: list[dict] = []

    class Capture(MockProvider):
        def __init__(self, target: set[str], **kw):
            super().__init__(**kw)
            self._target = target

        async def stream(self, messages, *, tools=None, temperature=None, max_tokens=None):
            for t in tools or []:
                self._target.add(t["function"]["name"])
            async for ch in super().stream(messages, tools=tools):
                yield ch

    async def _run() -> None:
        # 1. Default OFF: zero tool exposed
        rt_off = Runtime(storage=tmp_path / "off")
        await rt_off.run(Agent(id="a", model=Capture(seen_tools_off)), "hi", session_id="s_off")
        rt_off.close()
        assert "present_flow_graph" not in seen_tools_off

        # 2. Toggled ON: registers tool and emits durable `ui.present`
        rt_on = Runtime(storage=tmp_path / "on", enable_genui=True)
        unsub = rt_on.event_bus.subscribe(
            lambda ev: ui_events.append(ev.data) if ev.type == "ui.present" else None
        )
        turn = {"n": 0}

        def responder(msgs, tools):
            turn["n"] += 1
            if turn["n"] == 1:
                return ModelResponse(
                    content="",
                    tool_calls=[
                        ToolCall(
                            id="g1",
                            name="present_flow_graph",
                            arguments={
                                "title": "Runtime Flow",
                                "nodes_json": json.dumps([
                                    {"id": "app", "label": "App", "row": 1, "status": "done"},
                                    {"id": "rt", "label": "Runtime", "row": 2, "status": "active"},
                                ]),
                                "edges_json": json.dumps([{"from": "app", "to": "rt"}]),
                                "layout": "vertical",
                            },
                        )
                    ],
                )
            return ModelResponse(content="Presented graph.")

        await rt_on.run(Agent(id="a", model=Capture(seen_tools_on, responder=responder)), "Draw flow", session_id="s_on")
        unsub()
        # Verify durable persistence in SQLite events table
        persisted = rt_on.memory.session_events(session_id="s_on")
        rt_on.close()

        assert "present_flow_graph" in seen_tools_on
        assert len(ui_events) == 1
        assert ui_events[0]["component"] == "FlowGraph"
        assert any(e["type"] == "ui.present" for e in persisted)

    asyncio.run(_run())
