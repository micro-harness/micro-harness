# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/core/file_history.py - Backwards-compatible alias for harness.services.file_history.

"""Backwards-compatible module alias for `harness.services.file_history`."""

import sys as _sys
from ..services import file_history as _target

_sys.modules[__name__] = _target
