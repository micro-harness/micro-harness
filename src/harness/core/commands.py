# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/core/commands.py - Backwards-compatible alias for harness.extensibility.commands.

"""Backwards-compatible module alias for `harness.extensibility.commands`."""

import sys as _sys
from ..extensibility import commands as _target

_sys.modules[__name__] = _target
