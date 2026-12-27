# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/core/skills.py - Backwards-compatible alias for harness.extensibility.skills.

"""Backwards-compatible module alias for `harness.extensibility.skills`."""

import sys as _sys
from ..extensibility import skills as _target

_sys.modules[__name__] = _target
