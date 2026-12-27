# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/core/permissions.py - Backwards-compatible alias for harness.security.permissions.

"""Backwards-compatible module alias for `harness.security.permissions`."""

import sys as _sys
from ..security import permissions as _target

_sys.modules[__name__] = _target
