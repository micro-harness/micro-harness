# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/context/cache_break.py - Prompt cache break detection across turns.

"""Prompt cache break detection across turns (system, per-tool schemas, model, effort, TTL)."""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
import time
from typing import Any

MIN_CACHE_MISS_TOKENS = 2_000
CACHE_TTL_5MIN_S = 5 * 60.0
CACHE_TTL_1HOUR_S = 60 * 60.0
MAX_TRACKED_SOURCES = 10


def _stable_hash(obj: Any) -> str:
    try:
        raw = json.dumps(obj, sort_keys=True, ensure_ascii=False, default=str)
    except Exception:
        raw = str(obj)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


@dataclass(slots=True)
class CacheBreakReport:
    source: str
    broke: bool
    reasons: list[str] = field(default_factory=list)
    prev_cache_read_tokens: int = 0
    curr_cache_read_tokens: int = 0
    cache_drop_tokens: int = 0
    system_char_delta: int = 0
    added_tools: list[str] = field(default_factory=list)
    removed_tools: list[str] = field(default_factory=list)
    changed_tool_schemas: list[str] = field(default_factory=list)
    model_changed: bool = False
    effort_changed: bool = False
    ttl_expired: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "broke": self.broke,
            "reasons": list(self.reasons),
            "prev_cache_read_tokens": self.prev_cache_read_tokens,
            "curr_cache_read_tokens": self.curr_cache_read_tokens,
            "cache_drop_tokens": self.cache_drop_tokens,
            "system_char_delta": self.system_char_delta,
            "added_tools": list(self.added_tools),
            "removed_tools": list(self.removed_tools),
            "changed_tool_schemas": list(self.changed_tool_schemas),
            "model_changed": self.model_changed,
            "effort_changed": self.effort_changed,
            "ttl_expired": self.ttl_expired,
        }


@dataclass(slots=True)
class _SourceState:
    system_hash: str
    tools_hash: str
    per_tool_hashes: dict[str, str]
    system_char_count: int
    model: str
    effort: str
    last_ts: float
    call_count: int = 1
    prev_cache_read_tokens: int | None = None
    pending: CacheBreakReport | None = None


class PromptCacheTracker:
    """Detects and diagnoses prompt cache breaks between consecutive model turns."""

    def __init__(self, *, max_sources: int = MAX_TRACKED_SOURCES) -> None:
        self._max_sources = max(1, max_sources)
        self._states: dict[str, _SourceState] = {}
        self.history: list[CacheBreakReport] = []

    def record_request(
        self,
        source: str,
        *,
        system_prompt: str,
        tool_schemas: list[dict[str, Any]],
        model: str,
        effort: str = "high",
        now_ts: float | None = None,
    ) -> CacheBreakReport | None:
        """Hash current request prefix and diff against previous turn for `source`."""
        ts = time.monotonic() if now_ts is None else now_ts
        sys_hash = _stable_hash(system_prompt)
        per_tool: dict[str, str] = {}
        for t in tool_schemas:
            fn = t.get("function") if isinstance(t.get("function"), dict) else t
            tname = str(fn.get("name") or t.get("name") or "")
            if tname:
                per_tool[tname] = _stable_hash(t)
        tools_hash = _stable_hash(tool_schemas)

        prev = self._states.get(source)
        if prev is None:
            if len(self._states) >= self._max_sources:
                oldest_key = next(iter(self._states))
                self._states.pop(oldest_key, None)
            self._states[source] = _SourceState(
                system_hash=sys_hash,
                tools_hash=tools_hash,
                per_tool_hashes=per_tool,
                system_char_count=len(system_prompt),
                model=model,
                effort=effort,
                last_ts=ts,
            )
            return None

        reasons: list[str] = []
        sys_delta = len(system_prompt) - prev.system_char_count
        if sys_hash != prev.system_hash:
            reasons.append(f"system_prompt_changed ({sys_delta:+d} chars)")

        prev_names = set(prev.per_tool_hashes.keys())
        curr_names = set(per_tool.keys())
        added = sorted(curr_names - prev_names)
        removed = sorted(prev_names - curr_names)
        changed = sorted(n for n in (prev_names & curr_names) if prev.per_tool_hashes[n] != per_tool[n])
        if tools_hash != prev.tools_hash:
            if added:
                reasons.append(f"tools_added ({', '.join(added[:5])})")
            if removed:
                reasons.append(f"tools_removed ({', '.join(removed[:5])})")
            if changed:
                reasons.append(f"tool_schemas_changed ({', '.join(changed[:5])})")
            if not (added or removed or changed):
                reasons.append("tool_order_changed")

        model_changed = model != prev.model
        if model_changed:
            reasons.append(f"model_changed ({prev.model} -> {model})")

        effort_changed = effort != prev.effort
        if effort_changed:
            reasons.append(f"effort_changed ({prev.effort} -> {effort})")

        ttl_expired = (ts - prev.last_ts) >= CACHE_TTL_5MIN_S
        if ttl_expired and not reasons:
            reasons.append(f"cache_ttl_expired ({int(ts - prev.last_ts)}s idle)")

        report = CacheBreakReport(
            source=source,
            broke=bool(reasons),
            reasons=reasons,
            prev_cache_read_tokens=prev.prev_cache_read_tokens or 0,
            system_char_delta=sys_delta,
            added_tools=added,
            removed_tools=removed,
            changed_tool_schemas=changed,
            model_changed=model_changed,
            effort_changed=effort_changed,
            ttl_expired=ttl_expired,
        )
        prev.system_hash = sys_hash
        prev.tools_hash = tools_hash
        prev.per_tool_hashes = per_tool
        prev.system_char_count = len(system_prompt)
        prev.model = model
        prev.effort = effort
        prev.last_ts = ts
        prev.call_count += 1
        prev.pending = report
        return report

    def record_response(self, source: str, cache_read_tokens: int) -> CacheBreakReport | None:
        """Compare observed `cache_read_tokens` against prior turn to confirm real cache breaks."""
        st = self._states.get(source)
        if st is None:
            return None
        prev_tokens = st.prev_cache_read_tokens
        st.prev_cache_read_tokens = int(cache_read_tokens)
        rep = st.pending
        st.pending = None
        if rep is None:
            return None
        if prev_tokens is not None:
            drop = prev_tokens - int(cache_read_tokens)
            rep.prev_cache_read_tokens = prev_tokens
            rep.curr_cache_read_tokens = int(cache_read_tokens)
            rep.cache_drop_tokens = max(0, drop)
            if drop >= MIN_CACHE_MISS_TOKENS and not rep.broke:
                rep.broke = True
                rep.reasons.append(f"unexpected_cache_drop (-{drop} tokens)")
        if rep.broke:
            self.history.append(rep)
            if len(self.history) > 50:
                self.history = self.history[-50:]
        return rep

    def format_status(self, source: str = "main") -> str:
        st = self._states.get(source)
        if st is None:
            return "No cache telemetry recorded yet for this session."
        lines = [
            f"Cache tracker (`{source}`): calls={st.call_count}, model={st.model}, effort={st.effort}, "
            f"last_cache_read={st.prev_cache_read_tokens or 0} tokens"
        ]
        recent = [h for h in self.history if h.source == source][-5:]
        if not recent:
            lines.append("No prompt cache breaks detected.")
        else:
            lines.append("Recent cache breaks:")
            for r in recent:
                lines.append(f"- {', '.join(r.reasons)} (drop={r.cache_drop_tokens} tok)")
        return "\n".join(lines)
