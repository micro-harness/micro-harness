# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/core/prompt_suggestion.py - Backwards-compatible alias for harness.context.prompt_suggestion.

"""Backwards-compatible module alias for `harness.context.prompt_suggestion`."""

import sys as _sys
from ..context import prompt_suggestion as _target

_sys.modules[__name__] = _target
