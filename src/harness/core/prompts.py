# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/core/prompts.py - Backwards-compatible alias for harness.context.prompts.

"""Backwards-compatible module alias for `harness.context.prompts`."""

import sys as _sys
from ..context import prompts as _target

_sys.modules[__name__] = _target
