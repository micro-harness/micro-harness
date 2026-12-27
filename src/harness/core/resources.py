# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/core/resources.py - Backwards-compatible alias for harness.telemetry.resources.

"""Backwards-compatible module alias for `harness.telemetry.resources`."""

import sys as _sys
from ..telemetry import resources as _target

_sys.modules[__name__] = _target
