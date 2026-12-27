# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/core/compaction.py - Backwards-compatible alias for harness.context.compaction.

"""Backwards-compatible module alias for `harness.context.compaction`."""

import sys as _sys
from ..context import compaction as _target

_sys.modules[__name__] = _target
