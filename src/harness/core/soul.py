# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/core/soul.py - Backwards-compatible alias for harness.context.soul.

"""Backwards-compatible module alias for `harness.context.soul`."""

import sys as _sys
from ..context import soul as _target

_sys.modules[__name__] = _target
