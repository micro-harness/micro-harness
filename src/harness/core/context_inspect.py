# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/core/context_inspect.py - Backwards-compatible alias for harness.context.context_inspect.

"""Backwards-compatible module alias for `harness.context.context_inspect`."""

import sys as _sys
from ..context import context_inspect as _target

_sys.modules[__name__] = _target
