# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/core/session_memory.py - Backwards-compatible alias for harness.services.session_memory.

"""Backwards-compatible module alias for `harness.services.session_memory`."""

import sys as _sys
from ..services import session_memory as _target

_sys.modules[__name__] = _target
