# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/core/intelligent_ui_prompt.py - Backwards-compatible alias for harness.context.intelligent_ui_prompt.

"""Backwards-compatible module alias for `harness.context.intelligent_ui_prompt`."""

import sys as _sys
from ..context import intelligent_ui_prompt as _target

_sys.modules[__name__] = _target
