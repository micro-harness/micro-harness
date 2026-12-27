# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/core/extensions.py - Backwards-compatible alias for harness.extensibility.extensions.

"""Backwards-compatible module alias for `harness.extensibility.extensions`."""

import sys as _sys
from ..extensibility import extensions as _target

_sys.modules[__name__] = _target
