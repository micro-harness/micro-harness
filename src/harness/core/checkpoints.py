# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/core/checkpoints.py - Backwards-compatible alias for harness.services.checkpoints.

"""Backwards-compatible module alias for `harness.services.checkpoints`."""

import sys as _sys
from ..services import checkpoints as _target

_sys.modules[__name__] = _target
