# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/core/adaptation.py - Lightweight self-learning UserAdaptationEngine for `micro-harness`.

"""Lightweight self-learning UserAdaptationEngine for `micro-harness`.

Learns user tone, formality, verbosity preference, technical domains, thinking
style, explicit preferences, and corrections after just 2+ chat turns.

Design constraints:
- Zero external dependencies (stdlib only).
- Zero extra LLM calls (`O(L)` regex/token pass, `< 0.1 ms` per turn).
- Strictly bounded state (no unbounded profile growth over years).
- Reversible `attach(runtime)` hook into `agent/pre-step`.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
import json
import pathlib
import re
from typing import Any

from .types import Message, Role, StreamEvent

_CASUAL_RE = re.compile(r"\b(yo|hey|nah|yup|yeah|yep|gonna|wanna|kinda|pls|plz|bro|hm+|ok|cool|nice|rn|tbh|idk)\b", re.I)
_FORMAL_RE = re.compile(r"\b(please|kindly|would you|could you|regards|appreciate|therefore|however|furthermore)\b", re.I)
_DEEP_THINK_RE = re.compile(r"\b(why|architecture|tradeoff|design|optimize|benchmark|complexity|root cause|compare|analyze)\b", re.I)
_FAST_THINK_RE = re.compile(r"\b(quick|fast|just|tl;dr|tldr|short|brief|only|simple|start|go)\b", re.I)
_CORRECTION_RE = re.compile(r"\b(no,|not that|i meant|don't|do not|instead of|stop doing|wrong|actually,)\b", re.I)
_PREF_RE = re.compile(
    r"(?:^|[.,;]\s*)(?:i\s+(?:want|prefer|like|need)|always|never|don't|do not|keep\s+it|make\s+sure)\s+([^.!?\n]{4,80})",
    re.I,
)
_WORD_RE = re.compile(r"[A-Za-z][A-Za-z0-9_+-]{2,}")

_STOP_WORDS = frozenset(
    {
        "the", "and", "for", "that", "this", "with", "from", "have", "will", "what",
        "when", "where", "your", "you", "are", "was", "were", "can", "could", "would",
        "should", "just", "also", "want", "like", "make", "need", "does", "not", "but",
        "all", "any", "into", "some", "them", "then", "than", "here", "there", "now",
        "our", "how", "why", "who", "its", "use", "using", "add", "fix", "get", "set",
        "run", "see", "let", "its", "one", "two", "new", "more", "very", "after", "few",
        "only", "same", "even", "such", "about", "like", "work", "working", "thing",
    }
)


@dataclass(slots=True)
class UserProfile:
    turns: int = 0
    total_words: int = 0
    casual_hits: int = 0
    formal_hits: int = 0
    deep_hits: int = 0
    fast_hits: int = 0
    code_turns: int = 0
    preferences: list[str] = field(default_factory=list)
    corrections: list[str] = field(default_factory=list)
    topic_counts: dict[str, int] = field(default_factory=dict)

    @property
    def avg_words(self) -> float:
        return (self.total_words / self.turns) if self.turns else 0.0

    @property
    def verbosity(self) -> str:
        aw = self.avg_words
        if aw <= 12:
            return "terse"
        if aw <= 35:
            return "balanced"
        return "detailed"

    @property
    def formality(self) -> str:
        if self.casual_hits > self.formal_hits + 1:
            return "casual"
        if self.formal_hits > self.casual_hits + 1:
            return "formal"
        return "adaptive"

    @property
    def thinking_style(self) -> str:
        if self.deep_hits > self.fast_hits + 1:
            return "analytical"
        if self.fast_hits > self.deep_hits + 1:
            return "action-first"
        return "balanced"

    @property
    def top_topics(self) -> list[str]:
        return [k for k, _ in Counter(self.topic_counts).most_common(6)]

    def to_dict(self) -> dict[str, Any]:
        return {
            "turns": self.turns,
            "avg_words": round(self.avg_words, 1),
            "verbosity": self.verbosity,
            "formality": self.formality,
            "thinking_style": self.thinking_style,
            "code_ratio": round(self.code_turns / self.turns, 2) if self.turns else 0.0,
            "top_topics": self.top_topics,
            "preferences": list(self.preferences),
            "corrections": list(self.corrections),
            "raw": {
                "total_words": self.total_words,
                "casual_hits": self.casual_hits,
                "formal_hits": self.formal_hits,
                "deep_hits": self.deep_hits,
                "fast_hits": self.fast_hits,
                "code_turns": self.code_turns,
                "topic_counts": dict(self.topic_counts),
            },
        }


class UserAdaptationEngine:
    """Observes user turns and injects a compact, evolving adaptation block."""

    def __init__(
        self,
        storage_path: str | pathlib.Path | None = None,
        *,
        min_turns: int = 2,
        max_prefs: int = 24,
        max_corrections: int = 12,
        max_topics: int = 32,
    ) -> None:
        self._path = pathlib.Path(storage_path) if storage_path else None
        self.min_turns = max(1, min_turns)
        self.max_prefs = max_prefs
        self.max_corrections = max_corrections
        self.max_topics = max_topics
        self.profile = UserProfile()
        self._load()

    def _load(self) -> None:
        if self._path is None or not self._path.is_file():
            return
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except Exception:
            return
        raw = data.get("raw", {}) if isinstance(data, dict) else {}
        self.profile = UserProfile(
            turns=int(data.get("turns", 0)),
            total_words=int(raw.get("total_words", 0)),
            casual_hits=int(raw.get("casual_hits", 0)),
            formal_hits=int(raw.get("formal_hits", 0)),
            deep_hits=int(raw.get("deep_hits", 0)),
            fast_hits=int(raw.get("fast_hits", 0)),
            code_turns=int(raw.get("code_turns", 0)),
            preferences=list(data.get("preferences", []))[: self.max_prefs],
            corrections=list(data.get("corrections", []))[: self.max_corrections],
            topic_counts={str(k): int(v) for k, v in raw.get("topic_counts", {}).items()},
        )

    def _save(self) -> None:
        if self._path is None:
            return
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._path.write_text(json.dumps(self.profile.to_dict(), indent=2), encoding="utf-8")

    def observe(self, text: str) -> None:
        """Update the user model from a single user message in O(L) time."""
        clean = text.strip()
        if not clean:
            return
        # Ignore runtime XML wrappers if present
        clean = re.sub(r"<(?:visual_artifact|subagent_completion|system-reminder)\b[^>]*>[\s\S]*?</(?:visual_artifact|subagent_completion|system-reminder)>", " ", clean, flags=re.I).strip()
        if not clean:
            return

        p = self.profile
        words = _WORD_RE.findall(clean)
        p.turns += 1
        p.total_words += len(words)
        p.casual_hits += len(_CASUAL_RE.findall(clean))
        p.formal_hits += len(_FORMAL_RE.findall(clean))
        p.deep_hits += len(_DEEP_THINK_RE.findall(clean))
        p.fast_hits += len(_FAST_THINK_RE.findall(clean))
        if "```" in clean or "`" in clean or "Traceback" in clean:
            p.code_turns += 1

        # Topic counts (bounded)
        counts = Counter(p.topic_counts)
        for w in words:
            wl = w.lower()
            if wl not in _STOP_WORDS and len(wl) >= 3:
                counts[wl] += 1
        p.topic_counts = dict(counts.most_common(self.max_topics))

        # Explicit preferences
        for m in _PREF_RE.finditer(clean):
            phrase = m.group(0).strip(" .,;")
            if phrase and phrase not in p.preferences:
                p.preferences.append(phrase[:96])
                if len(p.preferences) > self.max_prefs:
                    p.preferences.pop(0)

        # Corrections / course-corrections
        if _CORRECTION_RE.search(clean):
            note = clean[:110].replace("\n", " ")
            if note not in p.corrections:
                p.corrections.append(note)
                if len(p.corrections) > self.max_corrections:
                    p.corrections.pop(0)

        self._save()

    def build_adaptation_block(self) -> str:
        """Render a compact ~60-90 token adaptation block once `min_turns` is reached."""
        p = self.profile
        if p.turns < self.min_turns:
            return ""
        lines = [
            f'<user_adaptation turns="{p.turns}">',
            f"Style: {p.verbosity} answers, {p.formality} tone, {p.thinking_style} reasoning.",
        ]
        if p.top_topics:
            lines.append(f"User domains: {', '.join(p.top_topics)}.")
        if p.preferences:
            lines.append("Preferences: " + "; ".join(p.preferences[-5:]) + ".")
        if p.corrections:
            lines.append("Recent corrections to respect: " + "; ".join(p.corrections[-3:]) + ".")
        lines.append("Adapt tone, depth, and vocabulary naturally without announcing this profile.")
        lines.append("</user_adaptation>")
        return "\n".join(lines)

    def attach(self, runtime: Any) -> Callable[[], None]:
        """Hook `agent/pre-step` to inject the learned user profile once per run."""

        async def _inject_profile(messages: list[Message], nxt: Callable[[list[Message]], Any]) -> list[Message]:
            block = self.build_adaptation_block()
            if not block:
                return await nxt(messages)
            # Avoid duplicate injection if already present
            if any("<user_adaptation" in m.content for m in messages):
                return await nxt(messages)
            # Insert right after system prompt so prompt caching stays friendly
            idx = 1 if messages and messages[0].role == Role.SYSTEM else 0
            updated = [*messages[:idx], Message(role=Role.USER, content=block), *messages[idx:]]
            await runtime.event_bus.emit(
                StreamEvent(
                    type="context.injection",
                    run_id="user-adaptation",
                    agent_id="adaptation",
                    session_id="",
                    data={
                        "source": "user-adaptation",
                        "form": "adaptive-profile",
                        "turns": self.profile.turns,
                        "verbosity": self.profile.verbosity,
                        "formality": self.profile.formality,
                        "thinking_style": self.profile.thinking_style,
                    },
                    durable=False,
                )
            )
            return await nxt(updated)

        return runtime.plugins.hook("agent/pre-step", _inject_profile)
