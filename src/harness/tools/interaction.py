# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/tools/interaction.py - Structured ask_user clarification tool (`ui.question` events).

"""Structured `ask_user` clarification tool emitting `ui.question` over SSE and waiting for reply."""

from __future__ import annotations

import asyncio
import json
import uuid
from typing import Any

from ..core.events import EventBus
from ..core.types import StreamEvent
from .base import ToolSpec

_PENDING_QUESTIONS: dict[str, tuple[str, asyncio.Future[dict[str, Any]]]] = {}
_INTERACTIVE_MODE: bool = False


def set_interactive_question_mode(enabled: bool) -> None:
    """Enable blocking wait for `ask_user` when an interactive UI/server is attached."""
    global _INTERACTIVE_MODE
    _INTERACTIVE_MODE = bool(enabled)


def resolve_pending_question(question_id: str, answer: dict[str, Any]) -> bool:
    """Resolve a waiting `ask_user` call with the user's answer."""
    entry = _PENDING_QUESTIONS.pop(question_id, None)
    if entry is None:
        return False
    _rid, fut = entry
    if not fut.done():
        fut.set_result(answer)
        return True
    return False


def cancel_pending_questions_for_run(run_id: str) -> int:
    """Abort any waiting `ask_user` calls belonging to `run_id`."""
    cancelled = 0
    for qid, (rid, fut) in list(_PENDING_QUESTIONS.items()):
        if rid == run_id:
            _PENDING_QUESTIONS.pop(qid, None)
            if not fut.done():
                fut.set_result({"skipped": True, "aborted": True})
                cancelled += 1
    return cancelled


def make_interaction_tools(
    *,
    event_bus: EventBus,
    run_id: str,
    agent_id: str,
    session_id: str,
    wait_for_answer: bool | None = None,
    timeout_s: float = 300.0,
) -> tuple[ToolSpec, ...]:
    """Expose `ask_user` for structured Tier 3 confirmations or ambiguous choices."""

    async def ask_user(
        question: str,
        options_json: str = "[]",
        header: str = "",
        multi_select: bool = False,
    ) -> str:
        """Emit a structured question (with optional choices) for the user and pause for answer."""
        q = (question or "").strip()
        if not q:
            return "ERROR: question must be non-empty."
        opts: list[str] = []
        if options_json and options_json.strip():
            try:
                raw = json.loads(options_json)
                if isinstance(raw, list):
                    opts = [str(x).strip() for x in raw if str(x).strip()][:8]
            except Exception as exc:
                return f"ERROR: invalid options_json: {exc}"

        qid = f"q_{uuid.uuid4().hex[:10]}"
        await event_bus.emit(
            StreamEvent(
                type="ui.question",
                run_id=run_id,
                agent_id=agent_id,
                session_id=session_id,
                data={
                    "question_id": qid,
                    "question": q,
                    "options": opts,
                    "header": (header or "").strip(),
                    "multi_select": bool(multi_select),
                },
                durable=True,
            )
        )

        should_wait = _INTERACTIVE_MODE if wait_for_answer is None else bool(wait_for_answer)
        if not should_wait:
            return json.dumps({"asked": True, "question_id": qid, "question": q, "options": opts})

        loop = asyncio.get_running_loop()
        fut: asyncio.Future[dict[str, Any]] = loop.create_future()
        _PENDING_QUESTIONS[qid] = (run_id, fut)
        try:
            ans = await asyncio.wait_for(fut, timeout=timeout_s)
        except asyncio.TimeoutError:
            ans = {"skipped": True, "reason": "timed out waiting for user answer"}
        finally:
            _PENDING_QUESTIONS.pop(qid, None)

        await event_bus.emit(
            StreamEvent(
                type="ui.question.settled",
                run_id=run_id,
                agent_id=agent_id,
                session_id=session_id,
                data={"question_id": qid, **ans},
                durable=True,
            )
        )
        return json.dumps({"question_id": qid, "question": q, **ans})

    return (
        ToolSpec(
            name="ask_user",
            fn=ask_user,
            description=(
                "Use this tool only when you are blocked on a decision that is genuinely the user's to make: "
                "one you cannot resolve from the request, the code, or sensible defaults.\n\n"
                "Reserve this for decisions where the user's answer changes what you do next — not for choices "
                "with a conventional default or facts you can verify in the codebase yourself. "
                "Make each question stand on its own: if it depends on something you found, say so briefly."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "question": {"type": "string"},
                    "options_json": {"type": "string", "description": "Optional JSON array of option strings."},
                    "header": {"type": "string", "description": "Optional short heading such as 'Confirm' or 'Target'."},
                    "multi_select": {"type": "boolean", "description": "Allow multiple selections. Defaults to false."},
                },
                "required": ["question"],
            },
            timeout_seconds=max(30.0, timeout_s + 10.0),
            access="read",
        ),
    )
