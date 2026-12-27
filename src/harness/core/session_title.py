# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/core/session_title.py - Backwards-compatible alias for harness.services.session_title.

"""Backwards-compatible module alias for `harness.services.session_title`."""

import sys as _sys
from ..services import session_title as _target

_sys.modules[__name__] = _target
