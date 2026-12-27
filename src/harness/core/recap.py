# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/core/recap.py - Backwards-compatible alias for harness.services.recap.

"""Backwards-compatible module alias for `harness.services.recap`."""

import sys as _sys
from ..services import recap as _target

_sys.modules[__name__] = _target
