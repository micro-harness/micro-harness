# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/core/jobs.py - Backwards-compatible alias for harness.services.jobs.

"""Backwards-compatible module alias for `harness.services.jobs`."""

import sys as _sys
from ..services import jobs as _target

_sys.modules[__name__] = _target
