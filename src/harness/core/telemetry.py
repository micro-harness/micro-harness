# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/core/telemetry.py - Backwards-compatible alias for harness.telemetry.telemetry.

"""Backwards-compatible module alias for `harness.telemetry.telemetry`."""

import sys as _sys
from ..telemetry import telemetry as _target

_sys.modules[__name__] = _target
