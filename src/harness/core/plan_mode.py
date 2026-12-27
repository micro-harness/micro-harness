# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/core/plan_mode.py - Backwards-compatible alias for harness.security.plan_mode.

"""Backwards-compatible module alias for `harness.security.plan_mode`."""

import sys as _sys
from ..security import plan_mode as _target

_sys.modules[__name__] = _target
