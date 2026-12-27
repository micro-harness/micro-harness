# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/services/session_search.py - Fuzzy & semantic cross-session search.

"""Cross-session search ranking exact tags > titles > branches > summaries > transcripts."""

from __future__ import annotations

import json
import re
from typing import Any

from ..core.types import Message, Role


def _score_session(entry: dict[str, Any], q_lower: str, tokens: list[str]) -> float:
    tag = str(entry.get("tag") or "").lower()
    title = str(entry.get("summary") or entry.get("title") or "").lower()
    branch = str(entry.get("branch") or "").lower()
    transcript = str(entry.get("transcript") or "").lower()
    sid = str(entry.get("session_id") or "").lower()

    score = 0.0
    if tag and tag == q_lower:
        score += 100.0
    elif tag and q_lower in tag:
        score += 60.0
    if q_lower in title:
        score += 50.0
    if q_lower in sid:
        score += 45.0
    if branch and q_lower in branch:
        score += 30.0
    if transcript and q_lower in transcript:
        score += 20.0

    for tok in tokens:
        if len(tok) < 2:
            continue
        if tok in tag:
            score += 12.0
        if tok in title:
            score += 8.0
        if tok in branch:
            score += 5.0
        if tok in transcript:
            score += 3.0
    return score


async def search_sessions(
    query: str,
    sessions: list[dict[str, Any]],
    *,
    provider: Any = None,
    limit: int = 10,
) -> list[dict[str, Any]]:
    """Rank sessions by relevance to `query` (deterministic scoring + optional LLM re-ranking)."""
    q = (query or "").strip()
    if not q or not sessions:
        return sessions[:limit]
    q_lower = q.lower()
    tokens = [t for t in re.split(r"\W+", q_lower) if t]

    scored: list[tuple[float, dict[str, Any]]] = []
    for s in sessions:
        sc = _score_session(s, q_lower, tokens)
        if sc > 0:
            scored.append((sc, s))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    candidates = [s for _, s in scored[: max(limit, 20)]]
    if not candidates:
        candidates = sessions[: min(len(sessions), 15)]

    if provider is None or len(candidates) <= 1:
        return candidates[:limit]

    try:
        listing = "\n".join(
            f"[{i}] id={s.get('session_id')} tag={s.get('tag', '')} title={str(s.get('summary') or '')[:100]}"
            for i, s in enumerate(candidates)
        )
        prompt = (
            f"Find sessions most relevant to query: {q!r}\n"
            'Respond ONLY with JSON: {"relevant_indices": [0, 1]}\n\n'
            f"{listing}"
        )
        chunks: list[str] = []
        async for ch in provider.stream([Message(role=Role.USER, content=prompt)], tools=None):
            if getattr(ch, "delta", None):
                chunks.append(str(ch.delta))
        raw = "".join(chunks)
        m = re.search(r"\{[\s\S]*\}", raw)
        if m:
            data = json.loads(m.group(0))
            indices = data.get("relevant_indices")
            if isinstance(indices, list):
                ranked = [candidates[i] for i in indices if isinstance(i, int) and 0 <= i < len(candidates)]
                if ranked:
                    return ranked[:limit]
    except Exception:
        pass
    return candidates[:limit]
