# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/providers/catalog.py - Lazy O(1) catalog loader for 225+ built-in providers.

"""Lazy O(1) catalog loader for 225+ built-in providers.

No HTTP client or vendor SDK is imported until a provider is actually invoked.
"""

from __future__ import annotations

import json
import pathlib
from typing import Any

from .base import ModelProvider, ModelSpec, ProviderProfile

_CATALOG_PATH = pathlib.Path(__file__).with_name("catalog.json")
_RAW_CACHE: dict[str, dict[str, Any]] | None = None
_PROVIDER_IDS: list[str] | None = None
_PROFILE_CACHE: dict[str, ProviderProfile] = {}


def _load_raw() -> dict[str, dict[str, Any]]:
    global _RAW_CACHE, _PROVIDER_IDS
    if _RAW_CACHE is None:
        _RAW_CACHE = json.loads(_CATALOG_PATH.read_text(encoding="utf-8"))
        _PROVIDER_IDS = list(_RAW_CACHE.keys())
    return _RAW_CACHE


def provider_count() -> int:
    _load_raw()
    return len(_PROVIDER_IDS or ())


def list_providers() -> list[str]:
    """Return all built-in provider IDs sorted alphabetically."""
    _load_raw()
    return list(_PROVIDER_IDS or ())


def get_provider(provider_id: str) -> ProviderProfile | None:
    """Look up a ProviderProfile in O(1) time (parsed lazily on first access)."""
    cached = _PROFILE_CACHE.get(provider_id)
    if cached is not None:
        return cached
    raw_map = _load_raw()
    raw = raw_map.pop(provider_id, None)
    if raw is None:
        return None
    models = {
        mid: ModelSpec(
            id=mid,
            context_window=int(m.get("ctx", 128_000)),
            max_tokens=int(m.get("max", 8_192)),
            reasoning=bool(m.get("r", 0)),
            supports_image=bool(m.get("img", 0)),
            supports_video=bool(m.get("vid", 0))
            or any(k in mid.lower() for k in ("nemotron-3.5-super", "gemini-2.5", "gemini-3")),
        )
        for mid, m in raw.get("models", {}).items()
    }
    profile = ProviderProfile(
        id=provider_id,
        name=raw.get("name", provider_id),
        base_url=raw.get("base_url", ""),
        env=tuple(raw.get("env", ())),
        transport=raw.get("transport", "openai_compat"),
        models=models,
    )
    _PROFILE_CACHE[provider_id] = profile
    return profile


def register_provider(profile: ProviderProfile) -> None:
    """Register or override a provider profile at runtime."""
    _PROFILE_CACHE[profile.id] = profile
    _load_raw()
    if _PROVIDER_IDS is not None and profile.id not in _PROVIDER_IDS:
        _PROVIDER_IDS.append(profile.id)
    assert _RAW_CACHE is not None
    _RAW_CACHE.pop(profile.id, None)


def parse_model_spec(spec: str) -> tuple[str, str]:
    """Parse 'provider:model' into (provider_id, model_id)."""
    if ":" in spec:
        pid, model_id = spec.split(":", 1)
        return pid.strip(), model_id.strip()
    # Infer obvious defaults when omitted
    lower = spec.lower()
    if lower.startswith("claude"):
        return "anthropic", spec
    if lower.startswith("gemini"):
        return "google", spec
    if lower.startswith("deepseek"):
        return "deepseek", spec
    if lower.startswith(("gpt-", "o1", "o3", "o4")):
        return "openai", spec
    return "openai", spec


_LIVE_CONTEXT_WINDOWS: dict[tuple[str, str], int] = {}


def record_context_window(provider_id: str, model_id: str, context_window: int) -> None:
    """Record a positive integer context window from a live `/models` listing or user override."""
    if isinstance(context_window, int) and not isinstance(context_window, bool) and context_window > 0:
        _LIVE_CONTEXT_WINDOWS[(provider_id, model_id)] = context_window


def resolve_context_window(provider_id: str, model_id: str) -> int:
    """Resolve context window in strict precedence order (no hardcoded family guesses):
    1. Live provider `/models` metadata or explicit user override (`_LIVE_CONTEXT_WINDOWS`)
    2. Built-in `catalog.json` exact provider + model match
    3. Built-in `catalog.json` cross-catalog exact or bare model id match
    4. `0` when unknown (never fabricates a fake limit)
    """
    live = _LIVE_CONTEXT_WINDOWS.get((provider_id, model_id))
    if live and live > 0:
        return live

    raw = _load_raw()
    prof = raw.get(provider_id)
    if prof:
        m = (prof.get("models") or {}).get(model_id)
        if m and m.get("ctx"):
            return int(m["ctx"])

    # Cross-catalog match by exact model id or bare trailing name (e.g. qwen/qwen4-35b-a3b)
    # Also match quantization/family variants (e.g. -bf16, -fp8) and take the conservative minimum.
    bare = model_id.rsplit("/", 1)[-1].lower()
    target_lower = model_id.lower()
    matches: list[int] = []
    for pdata in raw.values():
        models = pdata.get("models") or {}
        if model_id in models and models[model_id].get("ctx"):
            matches.append(int(models[model_id]["ctx"]))
        for mid, minfo in models.items():
            if not minfo.get("ctx"):
                continue
            ml = mid.lower()
            ml_bare = ml.rsplit("/", 1)[-1]
            if ml == target_lower or ml_bare == bare or ml_bare.startswith(bare + "-") or bare.startswith(ml_bare + "-"):
                matches.append(int(minfo["ctx"]))
    if matches:
        return min(matches)

    return 0


def resolve_model_provider(spec: str, *, api_key: str | None = None, base_url: str | None = None) -> ModelProvider:
    """Instantiate a lightweight shared transport for any catalog provider."""
    provider_id, model_id = parse_model_spec(spec)
    if provider_id == "mock":
        from .mock import MockProvider

        return MockProvider()

    profile = get_provider(provider_id)
    if profile is None:
        raise ValueError(f"Unknown provider {provider_id!r}. Use list_providers() to inspect {provider_count()} built-in providers.")

    from .transports import create_transport

    return create_transport(profile, model_id, api_key=api_key, base_url=base_url)
