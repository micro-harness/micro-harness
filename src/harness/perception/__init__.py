# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/perception/__init__.py - Built-in Mirage image handling pipeline.

"""Built-in Mirage image handling pipeline."""

from .mirage import (
    ImageInput,
    MiragePipeline,
    MirageResult,
    detect_image_info,
    scan_untrusted_text,
)

__all__ = [
    "ImageInput",
    "MiragePipeline",
    "MirageResult",
    "detect_image_info",
    "scan_untrusted_text",
]
