# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/providers/cost.py - Per-model token USD cost estimator.

"""Lightweight per-model token USD cost estimator."""

from __future__ import annotations

# (input_per_1m_usd, output_per_1m_usd, cached_input_per_1m_usd)
_PRICING_PER_1M: list[tuple[str, tuple[float, float, float]]] = [
    ("opus", (15.0, 75.0, 1.5)),
    ("sonnet", (3.0, 15.0, 0.3)),
    ("haiku", (0.8, 4.0, 0.08)),
    ("gpt-5", (2.5, 10.0, 0.25)),
    ("gpt-4o", (2.5, 10.0, 1.25)),
    ("o4-mini", (1.1, 4.4, 0.275)),
    ("gemini-3", (1.25, 5.0, 0.31)),
    ("gemini-2.5-pro", (1.25, 10.0, 0.31)),
    ("gemini-2.5-flash", (0.15, 0.60, 0.0375)),
    ("deepseek", (0.27, 1.10, 0.07)),
    ("nemotron", (0.20, 0.60, 0.05)),
]


def estimate_cost_usd(
    model_spec: str,
    input_tokens: int,
    output_tokens: int,
    cached_tokens: int = 0,
) -> float:
    """Estimate USD cost from token counts and model identifier."""
    low = (model_spec or "").lower()
    if low.startswith("mock"):
        return 0.0
    in_rate, out_rate, cache_rate = (0.5, 1.5, 0.1)
    for key, rates in _PRICING_PER_1M:
        if key in low:
            in_rate, out_rate, cache_rate = rates
            break
    non_cached_in = max(0, int(input_tokens) - max(0, int(cached_tokens)))
    cost = (
        (non_cached_in * in_rate)
        + (max(0, int(cached_tokens)) * cache_rate)
        + (max(0, int(output_tokens)) * out_rate)
    ) / 1_000_000.0
    return round(cost, 6)
