# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/memory/consolidation.py - Automatic memory consolidation (L1 session -> L2 episodes + L3 graph + summary).

"""Automatic memory consolidation (L1 session -> L2 episodes + L3 graph + summary).

Supports both:
- Zero-LLM rule-based consolidation (fast, offline, O(M) single pass).
- Optional LLM-assisted extraction using any ModelProvider (returns strict JSON).
"""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import re
from typing import Any

from ..core.types import Message, Role
from .manager import ScopedMemoryView

_DECISION_RE = re.compile(r"\b(decided|chose|selected|approved|using|switched to|prefer)\b", re.IGNORECASE)
_FACT_RE = re.compile(r"\b([A-Z][A-Za-z0-9_]+)\s+(uses|depends on|runs on|is built with)\s+([A-Z][A-Za-z0-9_\-.]+)")

_CONSOLIDATION_PROMPT = (
    "Extract durable knowledge from the session transcript below. "
    "Return ONLY valid JSON with keys:\n"
    '  "summary": string (1-2 sentences),\n'
    '  "entities": [{"name": string, "type": string, "attributes": object}],\n'
    '  "relations": [{"src": string, "rel": string, "dst": string}],\n'
    '  "lessons": [string]\n'
)


@dataclass(slots=True)
class ConsolidationReport:
    session_id: str
    summary: str = ""
    episodes_added: int = 0
    entities_added: int = 0
    relations_added: int = 0
    mode: str = "rule"
    lessons: list[str] = field(default_factory=list)


def _extract_json_block(text: str) -> dict[str, Any] | None:
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.DOTALL).strip()
    try:
        obj = json.loads(text)
        return obj if isinstance(obj, dict) else None
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", text, flags=re.DOTALL)
        if m:
            try:
                obj = json.loads(m.group(0))
                return obj if isinstance(obj, dict) else None
            except json.JSONDecodeError:
                return None
    return None


class MemoryConsolidator:
    """Consolidates L1 session turns into compact summaries, L2 episodes, and L3 graph facts."""

    def __init__(self, *, provider: Any | None = None) -> None:
        self._provider = provider

    async def consolidate(
        self,
        scoped_memory: ScopedMemoryView,
        *,
        limit: int = 40,
        provider: Any | None = None,
    ) -> ConsolidationReport:
        messages = scoped_memory.recent_session_messages(limit=limit)
        if not messages:
            return ConsolidationReport(session_id=scoped_memory.session_id)

        llm = provider if provider is not None else self._provider
        if llm is not None:
            report = await self._consolidate_llm(scoped_memory, messages, llm)
            if report is not None:
                return report

        return self._consolidate_rules(scoped_memory, messages)

    def _consolidate_rules(
        self,
        scoped_memory: ScopedMemoryView,
        messages: list[Message],
    ) -> ConsolidationReport:
        user_turns = [m.content.strip() for m in messages if m.role == Role.USER and m.content.strip()]
        assistant_turns = [m.content.strip() for m in messages if m.role == Role.ASSISTANT and m.content.strip()]
        summary_parts = []
        if user_turns:
            summary_parts.append(f"User asked: {user_turns[-1][:140]}")
        if assistant_turns:
            summary_parts.append(f"Outcome: {assistant_turns[-1][:140]}")
        summary = " | ".join(summary_parts) or "Session consolidated."

        entities_seen: dict[str, str] = {}
        relations_added = 0
        lessons: list[str] = []

        for m in messages:
            if not m.content:
                continue
            for src, verb, dst in _FACT_RE.findall(m.content):
                rel = verb.upper().replace(" ", "_")
                src_id = entities_seen.get(src) or scoped_memory.upsert_entity(src, entity_type="entity")
                entities_seen[src] = src_id
                dst_id = entities_seen.get(dst) or scoped_memory.upsert_entity(dst, entity_type="entity")
                entities_seen[dst] = dst_id
                scoped_memory.add_relation(src_id, rel, dst_id)
                relations_added += 1
            if _DECISION_RE.search(m.content):
                lessons.append(m.content.strip()[:160])

        episodes_added = 0
        if lessons:
            scoped_memory.record_episode(
                kind="consolidated",
                summary=summary[:240],
                outcome="; ".join(lessons[:3])[:300],
                lessons=lessons[:5],
            )
            episodes_added = 1

        scoped_memory.set_session_summary(summary)
        return ConsolidationReport(
            session_id=scoped_memory.session_id,
            summary=summary,
            episodes_added=episodes_added,
            entities_added=len(entities_seen),
            relations_added=relations_added,
            mode="rule",
            lessons=lessons[:5],
        )

    async def _consolidate_llm(
        self,
        scoped_memory: ScopedMemoryView,
        messages: list[Message],
        provider: Any,
    ) -> ConsolidationReport | None:
        transcript = "\n".join(f"{m.role}: {m.content[:400]}" for m in messages if m.content)
        prompt_msgs = [
            Message(role=Role.SYSTEM, content=_CONSOLIDATION_PROMPT),
            Message(role=Role.USER, content=transcript),
        ]
        try:
            resp = await provider.complete(prompt_msgs, max_tokens=1536)
        except Exception:
            return None
        parsed = _extract_json_block(resp.content)
        if parsed is None:
            return None

        summary = str(parsed.get("summary", "")).strip() or "Session consolidated."
        entities_map: dict[str, str] = {}
        for ent in parsed.get("entities") or []:
            if not isinstance(ent, dict) or not ent.get("name"):
                continue
            name = str(ent["name"]).strip()
            etype = str(ent.get("type", "concept")).strip()
            attrs = ent.get("attributes") if isinstance(ent.get("attributes"), dict) else {}
            eid = scoped_memory.upsert_entity(name, entity_type=etype, attributes=attrs)
            entities_map[name] = eid

        rel_count = 0
        for rel in parsed.get("relations") or []:
            if not isinstance(rel, dict):
                continue
            src = str(rel.get("src", "")).strip()
            dst = str(rel.get("dst", "")).strip()
            rtype = str(rel.get("rel", "RELATED_TO")).strip().upper().replace(" ", "_")
            if not src or not dst:
                continue
            src_id = entities_map.get(src) or scoped_memory.upsert_entity(src, entity_type="entity")
            entities_map[src] = src_id
            dst_id = entities_map.get(dst) or scoped_memory.upsert_entity(dst, entity_type="entity")
            entities_map[dst] = dst_id
            scoped_memory.add_relation(src_id, rtype, dst_id)
            rel_count += 1

        lessons = [str(x)[:200] for x in (parsed.get("lessons") or []) if x]
        scoped_memory.record_episode(
            kind="consolidated",
            summary=summary[:240],
            outcome="; ".join(lessons[:3])[:300],
            lessons=lessons[:6],
        )
        scoped_memory.set_session_summary(summary)
        return ConsolidationReport(
            session_id=scoped_memory.session_id,
            summary=summary,
            episodes_added=1,
            entities_added=len(entities_map),
            relations_added=rel_count,
            mode="llm",
            lessons=lessons[:6],
        )
