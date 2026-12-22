# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/architectures/__init__.py - Pluggable agent architectures.

"""Pluggable agent architectures."""

from .base import Architecture
from .react import ReActArchitecture

__all__ = ["Architecture", "ReActArchitecture"]
