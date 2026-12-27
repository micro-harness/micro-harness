# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/core/automations.py - Backwards-compatible alias for harness.services.automations.

"""Backwards-compatible module alias for `harness.services.automations`."""

import sys as _sys
from ..services import automations as _target

_sys.modules[__name__] = _target
