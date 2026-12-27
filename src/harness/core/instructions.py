# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/core/instructions.py - Backwards-compatible alias for harness.context.instructions.

"""Backwards-compatible module alias for `harness.context.instructions`."""

import sys as _sys
from ..context import instructions as _target

_sys.modules[__name__] = _target
