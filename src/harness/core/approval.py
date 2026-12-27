# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/core/approval.py - Backwards-compatible alias for harness.security.approval.

"""Backwards-compatible module alias for `harness.security.approval`."""

import sys as _sys
from ..security import approval as _target

_sys.modules[__name__] = _target
