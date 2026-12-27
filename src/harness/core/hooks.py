# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/core/hooks.py - Backwards-compatible alias for harness.extensibility.hooks.

"""Backwards-compatible module alias for `harness.extensibility.hooks`."""

import sys as _sys
from ..extensibility import hooks as _target

_sys.modules[__name__] = _target
