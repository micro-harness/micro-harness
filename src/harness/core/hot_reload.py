# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/core/hot_reload.py - Backwards-compatible alias for harness.extensibility.hot_reload.

"""Backwards-compatible module alias for `harness.extensibility.hot_reload`."""

import sys as _sys
from ..extensibility import hot_reload as _target

_sys.modules[__name__] = _target
