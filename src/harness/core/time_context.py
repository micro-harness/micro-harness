# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/core/time_context.py - Backwards-compatible alias for harness.context.time_context.

"""Backwards-compatible module alias for `harness.context.time_context`."""

import sys as _sys
from ..context import time_context as _target

_sys.modules[__name__] = _target
