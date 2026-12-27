# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/core/goals.py - Backwards-compatible alias for harness.services.goals.

"""Backwards-compatible module alias for `harness.services.goals`."""

import sys as _sys
from ..services import goals as _target

_sys.modules[__name__] = _target
