# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/core/repo_pulse.py - Backwards-compatible alias for harness.context.repo_pulse.

"""Backwards-compatible module alias for `harness.context.repo_pulse`."""

import sys as _sys
from ..context import repo_pulse as _target

_sys.modules[__name__] = _target
