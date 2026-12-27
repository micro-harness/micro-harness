# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/core/guards.py - Backwards-compatible alias for harness.security.guards.

"""Backwards-compatible module alias for `harness.security.guards`."""

import sys as _sys
from ..security import guards as _target

_sys.modules[__name__] = _target
