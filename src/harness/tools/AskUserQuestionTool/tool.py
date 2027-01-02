# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/tools/interaction.py - Structured AskUserQuestion tool (`ui.question` events).

"""Structured `ask_user` (AskUserQuestion) tool emitting `ui.question` over SSE and waiting for user answers."""

from __future__ import annotations

import asyncio
import json
import uuid
from typing import Any

from ...core.events import EventBus
from ...core.types import StreamEvent
from ..base import ToolSpec

_PENDING_QUESTIONS: dict[str, tuple[str, asyncio.Future[dict[str, Any]]]] = {}
_NON_BLOCKING_QUESTIONS: dict[str, dict[str, Any]] = {}
_INTERACTIVE_MODE: bool = False

ASK_USER_QUESTION_TOOL_DESCRIPTION = """\
Use this tool when you need to ask the user questions during execution. This allows you to:
1. Gather user preferences or requirements
2. Clarify ambiguous instructions
3. Get decisions on implementation choices as you work
4. Offer choices to the user about what direction to take.

Usage notes:
- Users will always be able to select "Other" to provide custom text input
- Use multiSelect: true to allow multiple answers to be selected for a question
- If you recommend a specific option, make that the first option in the list and add "(Recommended)" at the end of the label

Plan mode note: In plan mode, use this tool to clarify requirements or choose between approaches BEFORE finalizing your plan. Do NOT use this tool to ask "Is my plan ready?" or "Should I proceed?" - use exit_plan_mode for plan approval. IMPORTANT: Do not reference "the plan" in your questions because the user cannot see the plan in the UI until you call exit_plan_mode."""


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


def pop_non_blocking_question(question_id: str) -> dict[str, Any] | None:
    """Pop metadata for a non-blocking `ask_user` question when answered asynchronously."""
    return _NON_BLOCKING_QUESTIONS.pop(question_id, None)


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


def _normalize_questions(
    *,
    questions: list[dict[str, Any]] | str | None = None,
    question: str = "",
    options_json: str = "[]",
    header: str = "",
    multi_select: bool = False,
) -> tuple[list[dict[str, Any]], str | None]:
    """Validate and normalize 1-4 structured questions (with backwards-compatible single-question fallback)."""
    raw_list: list[Any] = []
    if questions is not None:
        if isinstance(questions, str):
            try:
                parsed = json.loads(questions)
                raw_list = parsed if isinstance(parsed, list) else []
            except Exception as exc:
                return [], f"ERROR: invalid questions JSON: {exc}"
        elif isinstance(questions, list):
            raw_list = questions

    if not raw_list and (question or "").strip():
        opts: list[dict[str, Any]] = []
        if options_json and options_json.strip():
            try:
                parsed_opts = json.loads(options_json)
                if isinstance(parsed_opts, list):
                    for item in parsed_opts[:8]:
                        if isinstance(item, dict):
                            lbl = str(item.get("label") or "").strip()
                            if lbl:
                                opt_obj: dict[str, Any] = {
                                    "label": lbl,
                                    "description": str(item.get("description") or "").strip(),
                                }
                                if item.get("preview"):
                                    opt_obj["preview"] = str(item["preview"])
                                opts.append(opt_obj)
                        else:
                            lbl = str(item).strip()
                            if lbl:
                                opts.append({"label": lbl, "description": ""})
            except Exception as exc:
                return [], f"ERROR: invalid options_json: {exc}"
        raw_list = [
            {
                "question": question.strip(),
                "header": (header or "Question").strip()[:12],
                "options": opts,
                "multiSelect": bool(multi_select),
            }
        ]

    if not raw_list:
        return [], "ERROR: must provide 1-4 questions."
    if len(raw_list) > 4:
        raw_list = raw_list[:4]

    normalized: list[dict[str, Any]] = []
    seen_questions: set[str] = set()
    for idx, item in enumerate(raw_list):
        if not isinstance(item, dict):
            return [], f"ERROR: question[{idx}] must be an object."
        q_text = str(item.get("question") or "").strip()
        if not q_text:
            return [], f"ERROR: question[{idx}].question must be non-empty."
        if q_text in seen_questions:
            return [], "ERROR: Question texts must be unique, option labels must be unique within each question."
        seen_questions.add(q_text)

        hdr = str(item.get("header") or "Question").strip()[:12] or "Question"
        ms = bool(item.get("multiSelect", item.get("multi_select", False)))
        raw_opts = item.get("options") or []
        norm_opts: list[dict[str, Any]] = []
        seen_labels: set[str] = set()
        if isinstance(raw_opts, list):
            for opt in raw_opts[:6]:
                if isinstance(opt, dict):
                    lbl = str(opt.get("label") or "").strip()
                    desc = str(opt.get("description") or "").strip()
                    prev = opt.get("preview")
                else:
                    lbl = str(opt).strip()
                    desc = ""
                    prev = None
                if not lbl:
                    continue
                if lbl in seen_labels:
                    return [], "ERROR: Question texts must be unique, option labels must be unique within each question."
                seen_labels.add(lbl)
                entry: dict[str, Any] = {"label": lbl, "description": desc}
                if prev is not None and str(prev):
                    entry["preview"] = str(prev)
                norm_opts.append(entry)

        normalized.append(
            {
                "question": q_text,
                "header": hdr,
                "options": norm_opts,
                "multiSelect": ms,
            }
        )

    return normalized, None


def format_answers_for_model(
    questions: list[dict[str, Any]],
    ans: dict[str, Any],
) -> str:
    """Format settled answers into the exact AskUserQuestion tool_result text."""
    if ans.get("skipped") or ans.get("aborted"):
        if ans.get("reason"):
            return f"User declined to answer questions ({ans['reason']})."
        return "User declined to answer questions."

    answers_map: dict[str, str] = {}
    raw_answers = ans.get("answers")
    if isinstance(raw_answers, dict) and raw_answers:
        for k, v in raw_answers.items():
            if str(k).strip() and str(v).strip():
                answers_map[str(k).strip()] = str(v).strip()
    else:
        # Legacy single-question {selected, custom} payload
        parts: list[str] = []
        sel = ans.get("selected")
        if isinstance(sel, list):
            parts.extend(str(x).strip() for x in sel if str(x).strip())
        cust = str(ans.get("custom") or "").strip()
        if cust:
            parts.append(cust)
        if parts and questions:
            answers_map[questions[0]["question"]] = ", ".join(parts)

    if not answers_map:
        return "User declined to answer questions."

    annotations = ans.get("annotations") if isinstance(ans.get("annotations"), dict) else {}
    rendered_parts: list[str] = []
    for q_text, answer_val in answers_map.items():
        seg = [f'"{q_text}"="{answer_val}"']
        ann = annotations.get(q_text)
        if isinstance(ann, dict):
            if ann.get("preview"):
                seg.append(f"selected preview:\n{ann['preview']}")
            if ann.get("notes"):
                seg.append(f"user notes: {ann['notes']}")
        rendered_parts.append(" ".join(seg))

    return (
        f"User has answered your questions: {', '.join(rendered_parts)}. "
        "You can now continue with the user's answers in mind."
    )


def make_interaction_tools(
    *,
    event_bus: EventBus,
    run_id: str,
    agent_id: str,
    session_id: str,
    wait_for_answer: bool | None = None,
    timeout_s: float = 1800.0,
) -> tuple[ToolSpec, ...]:
    """Expose `ask_user` (AskUserQuestion) for structured multi-question / MCQ + Other user prompts."""

    async def ask_user(
        questions: list[dict[str, Any]] | str | None = None,
        question: str = "",
        options_json: str = "[]",
        header: str = "",
        multi_select: bool = False,
        blocking: bool = True,
    ) -> str:
        """Ask the user 1-4 structured multiple-choice questions (with automatic Other custom input)."""
        norm_questions, err = _normalize_questions(
            questions=questions,
            question=question,
            options_json=options_json,
            header=header,
            multi_select=multi_select,
        )
        if err is not None:
            return err

        primary = norm_questions[0]
        flat_labels = [o["label"] for o in primary["options"]]
        qid = f"q_{uuid.uuid4().hex[:10]}"
        is_blocking = bool(blocking)

        await event_bus.emit(
            StreamEvent(
                type="ui.question",
                run_id=run_id,
                agent_id=agent_id,
                session_id=session_id,
                data={
                    "question_id": qid,
                    "questions": norm_questions,
                    "blocking": is_blocking,
                    # Legacy flat fields for single-question TUI / listeners
                    "question": primary["question"],
                    "options": flat_labels,
                    "header": primary["header"],
                    "multi_select": bool(primary["multiSelect"]),
                },
                durable=True,
            )
        )

        should_wait = (_INTERACTIVE_MODE if wait_for_answer is None else bool(wait_for_answer)) and is_blocking
        if not should_wait:
            if not is_blocking and _INTERACTIVE_MODE:
                _NON_BLOCKING_QUESTIONS[qid] = {
                    "run_id": run_id,
                    "agent_id": agent_id,
                    "session_id": session_id,
                    "questions": norm_questions,
                    "question": primary["question"],
                }
            return json.dumps(
                {
                    "asked": True,
                    "blocking": is_blocking,
                    "question_id": qid,
                    "questions": norm_questions,
                    "question": primary["question"],
                    "options": flat_labels,
                    "note": (
                        "Non-blocking question sent to user. Continue working with a sensible default; "
                        "if the user answers later, their response will arrive as live steering."
                    )
                    if not is_blocking
                    else "",
                }
            )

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
                data={"question_id": qid, "questions": norm_questions, **ans},
                durable=True,
            )
        )
        return format_answers_for_model(norm_questions, ans)

    async def ask_secret(
        key_name: str,
        file_path: str,
        format: str = "dotenv",
        prompt: str = "",
        header: str = "Credential",
    ) -> str:
        """Prompt the user to paste an API key or secret into a masked input and save it directly to file_path without exposing it in chat."""
        kname = (key_name or "").strip()
        fpath = (file_path or "").strip()
        fmt = (format or "dotenv").strip().lower()
        if fmt not in ("dotenv", "json", "raw"):
            fmt = "dotenv"
        if not fpath:
            return "ERROR: file_path is required."
        if fmt in ("dotenv", "json") and not kname:
            return "ERROR: key_name is required for dotenv/json format."

        q_text = (prompt or "").strip() or (
            f"Paste `{kname}` to save directly into `{fpath}` ({fmt}). The value will not appear in chat history."
        )
        qid = f"q_{uuid.uuid4().hex[:10]}"
        await event_bus.emit(
            StreamEvent(
                type="ui.question",
                run_id=run_id,
                agent_id=agent_id,
                session_id=session_id,
                data={
                    "question_id": qid,
                    "is_secret": True,
                    "key_name": kname,
                    "file_path": fpath,
                    "format": fmt,
                    "question": q_text,
                    "header": (header or "Credential").strip()[:16],
                    "options": [],
                    "multi_select": False,
                },
                durable=True,
            )
        )

        should_wait = _INTERACTIVE_MODE if wait_for_answer is None else bool(wait_for_answer)
        if not should_wait:
            return json.dumps({"asked": True, "question_id": qid, "is_secret": True, "key_name": kname, "file_path": fpath})

        loop = asyncio.get_running_loop()
        fut: asyncio.Future[dict[str, Any]] = loop.create_future()
        _PENDING_QUESTIONS[qid] = (run_id, fut)
        try:
            ans = await asyncio.wait_for(fut, timeout=timeout_s)
        except asyncio.TimeoutError:
            ans = {"skipped": True, "reason": "timed out waiting for credential"}
        finally:
            _PENDING_QUESTIONS.pop(qid, None)

        safe_settled = {
            "question_id": qid,
            "is_secret": True,
            "key_name": kname,
            "file_path": str(ans.get("file_path") or fpath),
            "saved": bool(ans.get("saved", False)),
            "skipped": bool(ans.get("skipped", False)),
        }
        await event_bus.emit(
            StreamEvent(
                type="ui.question.settled",
                run_id=run_id,
                agent_id=agent_id,
                session_id=session_id,
                data=safe_settled,
                durable=True,
            )
        )
        note_text = str(ans.get("custom") or ans.get("note") or "").strip()
        if safe_settled["saved"]:
            msg = f"Saved `{kname}` directly to `{safe_settled['file_path']}` ({fmt}). The secret value was redacted from chat and memory."
            if note_text:
                msg += f" User note: {note_text}"
            return msg
        if safe_settled["skipped"]:
            if note_text:
                return f"User skipped saving `{kname}` and added note: {note_text}"
            return f"User skipped saving `{kname}`."
        return f"ERROR: `{kname}` was not saved (no secret_value received; please refresh the Web UI and retry)."

    return (
        ToolSpec(
            name="ask_user",
            fn=ask_user,
            description=ASK_USER_QUESTION_TOOL_DESCRIPTION,
            parameters={
                "type": "object",
                "properties": {
                    "questions": {
                        "type": "array",
                        "description": "Questions to ask the user (1-4 questions).",
                        "minItems": 1,
                        "maxItems": 4,
                        "items": {
                            "type": "object",
                            "properties": {
                                "question": {
                                    "type": "string",
                                    "description": "The complete question to ask the user. Clear, specific, ends with '?'.",
                                },
                                "header": {
                                    "type": "string",
                                    "description": "Very short label displayed as a chip/tag (max 12 chars), e.g. 'Auth method', 'Library', 'Approach'.",
                                },
                                "options": {
                                    "type": "array",
                                    "description": "2-4 distinct choices. Do NOT add an 'Other' option — it is provided automatically.",
                                    "minItems": 2,
                                    "maxItems": 4,
                                    "items": {
                                        "type": "object",
                                        "properties": {
                                            "label": {
                                                "type": "string",
                                                "description": "Concise choice text (1-5 words). Add '(Recommended)' at end if recommended.",
                                            },
                                            "description": {
                                                "type": "string",
                                                "description": "Explanation of what this option means or trade-offs.",
                                            },
                                            "preview": {
                                                "type": "string",
                                                "description": "Optional preview snippet/mockup for single-select comparisons.",
                                            },
                                        },
                                        "required": ["label", "description"],
                                    },
                                },
                                "multiSelect": {
                                    "type": "boolean",
                                    "description": "Allow multiple selections. Defaults to false.",
                                    "default": False,
                                },
                            },
                            "required": ["question", "header", "options", "multiSelect"],
                        },
                    },
                    "blocking": {
                        "type": "boolean",
                        "description": "Set to false for non-blocking/optional questions so you can keep working immediately while the user answers; their answer arrives later as steering. Defaults to true.",
                        "default": True,
                    },
                },
                "required": ["questions"],
            },
            timeout_seconds=max(30.0, timeout_s + 10.0),
            access="read",
            # CRITICAL: requires user interaction — NEVER pre-execute while LLM is still streaming!
            is_concurrency_safe=False,
        ),
        ToolSpec(
            name="ask_secret",
            fn=ask_secret,
            description=(
                "Prompt the user with a masked credential input to save an API key or secret directly into a config file "
                "(dotenv, json, or raw) without ever exposing the secret in chat history, tool output, or LLM context."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "key_name": {"type": "string", "description": "Environment variable or JSON key name (e.g. GROQ_API_KEY)."},
                    "file_path": {"type": "string", "description": "Target file path (e.g. ~/.config/watch/.env)."},
                    "format": {"type": "string", "enum": ["dotenv", "json", "raw"], "default": "dotenv"},
                    "prompt": {"type": "string", "description": "Optional short instruction shown to the user."},
                    "header": {"type": "string", "description": "Short badge label (default 'Credential')."},
                },
                "required": ["key_name", "file_path"],
            },
            timeout_seconds=max(30.0, timeout_s + 10.0),
            access="write",
            is_concurrency_safe=False,
        ),
    )
