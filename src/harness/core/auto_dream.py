# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/core/auto_dream.py - Backwards-compatible alias for harness.services.auto_dream.

"""Backwards-compatible module alias for `harness.services.auto_dream`."""

import sys as _sys
from ..services import auto_dream as _target

_sys.modules[__name__] = _target
