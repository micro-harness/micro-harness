# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/tools/interaction.py - Backwards-compatible facade for AskUserQuestionTool/.

"""Backwards-compatible re-export of `harness.tools.AskUserQuestionTool`."""

from .AskUserQuestionTool.tool import (
    ASK_USER_QUESTION_TOOL_DESCRIPTION,
    _INTERACTIVE_MODE,
    _PENDING_QUESTIONS,
    _normalize_questions,
    cancel_pending_questions_for_run,
    format_answers_for_model,
    make_interaction_tools,
    pop_non_blocking_question,
    resolve_pending_question,
    set_interactive_question_mode,
)

__all__ = [
    "ASK_USER_QUESTION_TOOL_DESCRIPTION",
    "_INTERACTIVE_MODE",
    "_PENDING_QUESTIONS",
    "_normalize_questions",
    "cancel_pending_questions_for_run",
    "format_answers_for_model",
    "make_interaction_tools",
    "pop_non_blocking_question",
    "resolve_pending_question",
    "set_interactive_question_mode",
]
