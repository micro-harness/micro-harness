# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/memory/manager.py - Zero-dependency L1-L4 hierarchical MemoryManager backed by SQLite WAL + FTS5.

"""Zero-dependency L1-L4 hierarchical MemoryManager backed by SQLite WAL + FTS5.

Key invariants:
- O(1) WAL appends for L1 session messages and durable events.
- O(log N + K) FTS5 episodic retrieval; never dumps lifetime memory into context.
- Bounded BFS traversal on indexed `(namespace, src_id, valid_to)` / `dst_id` graph tables.
- Temporal validity (`valid_from`, `valid_to`), provenance, confidence, and explicit forgetting.
- Strict namespace isolation via `ScopedMemoryView`.
- Versioned JSONL `export()` / `import_from()` portability.
"""

from __future__ import annotations

from collections import deque
from contextlib import contextmanager
import json
import pathlib
import re
import sqlite3
import time
from typing import Any

from ..core.context import estimate_tokens
from ..core.types import Message, Provenance, StreamEvent, new_id

SCHEMA_VERSION = 1

_SCHEMA_SQL = """
PRAGMA journal_mode = WAL;
PRAGMA synchronous = NORMAL;
PRAGMA temp_store = MEMORY;
PRAGMA cache_size = -16384;

CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    session_id TEXT PRIMARY KEY,
    agent_id TEXT NOT NULL,
    namespace TEXT NOT NULL,
    summary TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS session_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    namespace TEXT NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    tool_calls_json TEXT NOT NULL DEFAULT '[]',
    tool_call_id TEXT,
    name TEXT,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_smsg_session ON session_messages(session_id, id);

CREATE VIRTUAL TABLE IF NOT EXISTS session_messages_fts USING fts5(
    session_id UNINDEXED,
    role UNINDEXED,
    content
);

CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    seq INTEGER NOT NULL,
    type TEXT NOT NULL,
    run_id TEXT NOT NULL,
    agent_id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    data_json TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_events_run ON events(run_id, seq);
CREATE INDEX IF NOT EXISTS idx_events_session ON events(session_id, id);

CREATE TABLE IF NOT EXISTS episodes (
    id TEXT PRIMARY KEY,
    namespace TEXT NOT NULL,
    agent_id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    summary TEXT NOT NULL,
    outcome TEXT NOT NULL DEFAULT '',
    lessons_json TEXT NOT NULL DEFAULT '[]',
    confidence REAL NOT NULL DEFAULT 1.0,
    provenance_json TEXT NOT NULL DEFAULT '{}',
    occurred_at REAL NOT NULL,
    forgotten_at REAL
);
CREATE INDEX IF NOT EXISTS idx_ep_ns_time ON episodes(namespace, occurred_at DESC);

CREATE VIRTUAL TABLE IF NOT EXISTS episodes_fts USING fts5(
    episode_id UNINDEXED,
    namespace UNINDEXED,
    summary,
    outcome,
    lessons_json
);

CREATE TABLE IF NOT EXISTS entities (
    id TEXT PRIMARY KEY,
    namespace TEXT NOT NULL,
    name TEXT NOT NULL,
    entity_type TEXT NOT NULL DEFAULT 'concept',
    attributes_json TEXT NOT NULL DEFAULT '{}',
    confidence REAL NOT NULL DEFAULT 1.0,
    provenance_json TEXT NOT NULL DEFAULT '{}',
    valid_from REAL NOT NULL,
    valid_to REAL,
    forgotten_at REAL
);
CREATE INDEX IF NOT EXISTS idx_ent_ns_name ON entities(namespace, name, valid_to);

CREATE TABLE IF NOT EXISTS relations (
    id TEXT PRIMARY KEY,
    namespace TEXT NOT NULL,
    src_id TEXT NOT NULL,
    rel_type TEXT NOT NULL,
    dst_id TEXT NOT NULL,
    attributes_json TEXT NOT NULL DEFAULT '{}',
    confidence REAL NOT NULL DEFAULT 1.0,
    provenance_json TEXT NOT NULL DEFAULT '{}',
    valid_from REAL NOT NULL,
    valid_to REAL,
    forgotten_at REAL
);
CREATE INDEX IF NOT EXISTS idx_rel_src ON relations(namespace, src_id, valid_to);
CREATE INDEX IF NOT EXISTS idx_rel_dst ON relations(namespace, dst_id, valid_to);
"""

_FTS_TOKEN_RE = re.compile(r"[A-Za-z0-9_]{2,}")


def _to_fts_query(text: str) -> str:
    tokens = _FTS_TOKEN_RE.findall(text)
    if not tokens:
        return ""
    # Deduplicate while preserving order, cap at 12 terms for O(log N) speed
    seen: list[str] = []
    for t in tokens:
        tl = t.lower()
        if tl not in seen:
            seen.append(tl)
        if len(seen) >= 12:
            break
    return " OR ".join(f'"{t}"' for t in seen)


class MemoryManager:
    """Persistent hierarchical memory engine (L1-L4) with SQLite WAL + FTS5."""

    def __init__(self, db_path: str | pathlib.Path = ":memory:") -> None:
        self._db_path = str(db_path)
        self._batch_depth = 0
        self._conn = sqlite3.connect(self._db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(_SCHEMA_SQL)
        # Backward-compatible schema migration for pinned / archived session flags
        sess_cols = {row["name"] for row in self._conn.execute("PRAGMA table_info(sessions)").fetchall()}
        if "pinned" not in sess_cols:
            self._conn.execute("ALTER TABLE sessions ADD COLUMN pinned INTEGER NOT NULL DEFAULT 0")
        if "archived" not in sess_cols:
            self._conn.execute("ALTER TABLE sessions ADD COLUMN archived INTEGER NOT NULL DEFAULT 0")
        self._conn.execute(
            "INSERT OR REPLACE INTO meta(key, value) VALUES ('schema_version', ?)",
            (str(SCHEMA_VERSION),),
        )
        self._conn.commit()

    def _maybe_commit(self) -> None:
        if self._batch_depth == 0:
            self._conn.commit()

    @contextmanager
    def batch(self):
        """Coalesce multiple writes inside one SQLite transaction."""
        self._batch_depth += 1
        try:
            yield self
        except BaseException:
            self._batch_depth -= 1
            if self._batch_depth == 0:
                self._conn.rollback()
            raise
        else:
            self._batch_depth -= 1
            if self._batch_depth == 0:
                self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    def scope(
        self,
        *,
        agent_id: str,
        session_id: str,
        namespace: str | None = None,
        shared_namespaces: tuple[str, ...] = (),
    ) -> ScopedMemoryView:
        ns = namespace or f"private:{agent_id}"
        return ScopedMemoryView(
            manager=self,
            agent_id=agent_id,
            session_id=session_id,
            namespace=ns,
            read_namespaces=(ns, *shared_namespaces),
        )

    def record_event(self, ev: StreamEvent) -> None:
        self._conn.execute(
            "INSERT INTO events(seq, type, run_id, agent_id, session_id, data_json, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (ev.seq, ev.type, ev.run_id, ev.agent_id, ev.session_id, json.dumps(ev.data), ev.timestamp),
        )
        self._maybe_commit()

    def session_events(self, *, session_id: str, limit: int = 500) -> list[dict[str, Any]]:
        """Return durable events for a session in chronological order."""
        rows = self._conn.execute(
            "SELECT seq, type, run_id, agent_id, session_id, data_json, created_at "
            "FROM events WHERE session_id = ? ORDER BY id ASC LIMIT ?",
            (session_id, limit),
        ).fetchall()
        out: list[dict[str, Any]] = []
        for r in rows:
            try:
                data = json.loads(r["data_json"]) if r["data_json"] else {}
            except Exception:
                data = {}
            out.append(
                {
                    "seq": int(r["seq"]),
                    "type": str(r["type"]),
                    "run_id": str(r["run_id"]),
                    "agent_id": str(r["agent_id"]),
                    "session_id": str(r["session_id"]),
                    "data": data,
                    "ts": float(r["created_at"]),
                }
            )
        return out

    def ensure_session(self, *, session_id: str, agent_id: str, namespace: str) -> None:
        now = time.time()
        self._conn.execute(
            "INSERT OR IGNORE INTO sessions(session_id, agent_id, namespace, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (session_id, agent_id, namespace, now, now),
        )
        self._maybe_commit()

    def set_session_summary(self, *, session_id: str, summary: str) -> None:
        self._conn.execute(
            "UPDATE sessions SET summary = ?, updated_at = ? WHERE session_id = ?",
            (summary, time.time(), session_id),
        )
        self._maybe_commit()

    def get_session_summary(self, *, session_id: str) -> str:
        row = self._conn.execute("SELECT summary FROM sessions WHERE session_id = ?", (session_id,)).fetchone()
        return str(row["summary"]) if row else ""

    def list_sessions(self, *, limit: int = 100) -> list[dict[str, Any]]:
        from ..core.session_title import derive_fallback_title

        rows = self._conn.execute(
            "SELECT s.session_id, s.agent_id, s.namespace, s.summary, s.created_at, s.updated_at, "
            "COALESCE(s.pinned, 0) AS pinned, COALESCE(s.archived, 0) AS archived, "
            "(SELECT m.content FROM session_messages m "
            " WHERE m.session_id = s.session_id AND m.role = 'user' "
            " ORDER BY m.id ASC LIMIT 1) AS first_prompt "
            "FROM sessions s ORDER BY COALESCE(s.pinned, 0) DESC, s.updated_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
        out: list[dict[str, Any]] = []
        for r in rows:
            item = dict(r)
            first_prompt = str(item.pop("first_prompt", "") or "")
            summary = str(item.get("summary") or "").strip()
            if not summary and first_prompt:
                cleaned = re.sub(r"<visual_artifact\b[^>]*>[\s\S]*?</visual_artifact>\s*", "", first_prompt, flags=re.I).strip()
                summary = derive_fallback_title(cleaned)
                item["summary"] = summary
            item["title"] = summary or str(item["session_id"])
            item["pinned"] = bool(item.get("pinned"))
            item["archived"] = bool(item.get("archived"))
            out.append(item)
        return out

    def update_session(
        self,
        *,
        session_id: str,
        summary: str | None = None,
        pinned: bool | None = None,
        archived: bool | None = None,
    ) -> dict[str, Any]:
        exists = self._conn.execute("SELECT session_id FROM sessions WHERE session_id = ?", (session_id,)).fetchone()
        if exists is None:
            now = time.time()
            self._conn.execute(
                "INSERT INTO sessions(session_id, agent_id, namespace, summary, created_at, updated_at, pinned, archived) "
                "VALUES (?, 'default', 'default', ?, ?, ?, ?, ?)",
                (session_id, summary or "", now, now, int(bool(pinned)), int(bool(archived))),
            )
        else:
            sets: list[str] = []
            vals: list[Any] = []
            if summary is not None:
                sets.append("summary = ?")
                vals.append(summary.strip()[:160])
            if pinned is not None:
                sets.append("pinned = ?")
                vals.append(1 if pinned else 0)
                if pinned:
                    sets.append("archived = 0")
            if archived is not None:
                sets.append("archived = ?")
                vals.append(1 if archived else 0)
                if archived:
                    sets.append("pinned = 0")
            if sets:
                sets.append("updated_at = ?")
                vals.append(time.time())
                vals.append(session_id)
                self._conn.execute(f"UPDATE sessions SET {', '.join(sets)} WHERE session_id = ?", vals)
        self._maybe_commit()
        row = self._conn.execute(
            "SELECT session_id, summary, COALESCE(pinned, 0) AS pinned, COALESCE(archived, 0) AS archived, updated_at "
            "FROM sessions WHERE session_id = ?",
            (session_id,),
        ).fetchone()
        if row is None:
            return {"session_id": session_id}
        d = dict(row)
        d["pinned"] = bool(d.get("pinned"))
        d["archived"] = bool(d.get("archived"))
        d["title"] = str(d.get("summary") or session_id)
        return d

    def delete_session(self, *, session_id: str) -> bool:
        cur = self._conn.execute("DELETE FROM sessions WHERE session_id = ?", (session_id,))
        self._conn.execute("DELETE FROM session_messages WHERE session_id = ?", (session_id,))
        self._conn.execute("DELETE FROM session_messages_fts WHERE session_id = ?", (session_id,))
        self._conn.execute("DELETE FROM events WHERE session_id = ?", (session_id,))
        self._maybe_commit()
        return cur.rowcount > 0

    def export_session_markdown(self, *, session_id: str) -> str:
        title = self.get_session_summary(session_id=session_id) or session_id
        msgs = self.recent_session_messages(session_id=session_id, limit=500)
        lines = [f"# {title}", "", f"- Session: `{session_id}`", ""]
        for m in msgs:
            role_hdr = "User" if str(m.role) == "user" else ("Assistant" if str(m.role) == "assistant" else str(m.role).title())
            if m.content and m.content.strip():
                lines.append(f"## {role_hdr}")
                lines.append("")
                lines.append(m.content.strip())
                lines.append("")
        return "\n".join(lines).rstrip() + "\n"

    def search_sessions(self, query: str, *, limit: int = 10) -> list[dict[str, Any]]:
        """Full-text FTS5 search across all persisted session messages."""
        fts_q = _to_fts_query(query)
        if not fts_q:
            return []
        rows = self._conn.execute(
            "SELECT session_id, role, snippet(session_messages_fts, 2, '[', ']', '...', 16) AS snippet, bm25(session_messages_fts) AS rank "
            "FROM session_messages_fts WHERE session_messages_fts MATCH ? "
            "ORDER BY rank ASC LIMIT ?",
            (fts_q, limit),
        ).fetchall()
        return [dict(r) for r in rows]

    def fork_session(self, *, src_session_id: str, new_session_id: str | None = None, up_to_count: int | None = None) -> str:
        src = self._conn.execute(
            "SELECT agent_id, namespace, summary FROM sessions WHERE session_id = ?",
            (src_session_id,),
        ).fetchone()
        if src is None:
            raise KeyError(f"Unknown session: {src_session_id!r}")
        dst = new_session_id or new_id("sess")
        now = time.time()
        self._conn.execute(
            "INSERT INTO sessions(session_id, agent_id, namespace, summary, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (dst, src["agent_id"], src["namespace"], src["summary"], now, now),
        )
        rows = self._conn.execute(
            "SELECT namespace, role, content, tool_calls_json, tool_call_id, name, created_at "
            "FROM session_messages WHERE session_id = ? ORDER BY id ASC",
            (src_session_id,),
        ).fetchall()
        if up_to_count is not None:
            rows = rows[: max(0, up_to_count)]
        for r in rows:
            self._conn.execute(
                "INSERT INTO session_messages(session_id, namespace, role, content, tool_calls_json, tool_call_id, name, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (dst, r["namespace"], r["role"], r["content"], r["tool_calls_json"], r["tool_call_id"], r["name"], r["created_at"]),
            )
        self._maybe_commit()
        return dst

    def revert_to_user_turn(self, *, session_id: str, user_turn_index: int) -> dict[str, Any]:
        """Rewind a session to immediately before the Nth (0-based) user message and rebuild FTS."""
        user_rows = self._conn.execute(
            "SELECT id, content FROM session_messages WHERE session_id = ? AND role = 'user' ORDER BY id ASC",
            (session_id,),
        ).fetchall()
        if user_turn_index < 0 or user_turn_index >= len(user_rows):
            raise IndexError(f"user_turn_index {user_turn_index} out of range (0..{len(user_rows) - 1})")
        target_id = int(user_rows[user_turn_index]["id"])
        reverted_prompt = str(user_rows[user_turn_index]["content"])
        removed_row = self._conn.execute(
            "SELECT COUNT(*) AS cnt FROM session_messages WHERE session_id = ? AND id >= ?",
            (session_id, target_id),
        ).fetchone()
        removed_count = int(removed_row["cnt"]) if removed_row else 0
        self._conn.execute(
            "DELETE FROM session_messages WHERE session_id = ? AND id >= ?",
            (session_id, target_id),
        )
        # Rebuild FTS entries for this session so search stays consistent.
        self._conn.execute("DELETE FROM session_messages_fts WHERE session_id = ?", (session_id,))
        remaining = self._conn.execute(
            "SELECT role, content FROM session_messages WHERE session_id = ? ORDER BY id ASC",
            (session_id,),
        ).fetchall()
        for r in remaining:
            if r["content"]:
                self._conn.execute(
                    "INSERT INTO session_messages_fts(session_id, role, content) VALUES (?, ?, ?)",
                    (session_id, str(r["role"]), str(r["content"])),
                )
        self._conn.execute(
            "UPDATE sessions SET updated_at = ? WHERE session_id = ?",
            (time.time(), session_id),
        )
        self._maybe_commit()
        return {
            "session_id": session_id,
            "user_turn_index": user_turn_index,
            "reverted_prompt": reverted_prompt,
            "removed_count": removed_count,
            "kept_count": len(remaining),
        }

    def last_permission_mode(self, *, session_id: str) -> str | None:
        row = self._conn.execute(
            "SELECT data_json FROM events WHERE session_id = ? AND type = 'permission.mode' ORDER BY id DESC LIMIT 1",
            (session_id,),
        ).fetchone()
        if row is None:
            return None
        try:
            data = json.loads(row["data_json"])
            mode = data.get("mode")
            return str(mode) if mode else None
        except json.JSONDecodeError:
            return None

    def append_session_message(self, *, session_id: str, namespace: str, msg: Message) -> None:
        tcs = json.dumps([tc.to_dict() for tc in msg.tool_calls]) if msg.tool_calls else "[]"
        tcs = json.dumps([tc.to_dict() for tc in msg.tool_calls]) if msg.tool_calls else "[]"
        self._conn.execute(
            "INSERT INTO session_messages(session_id, namespace, role, content, tool_calls_json, tool_call_id, name, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (session_id, namespace, str(msg.role), msg.content, tcs, msg.tool_call_id, msg.name, msg.created_at),
        )
        if msg.content:
            self._conn.execute(
                "INSERT INTO session_messages_fts(session_id, role, content) VALUES (?, ?, ?)",
                (session_id, str(msg.role), msg.content),
            )
        self._conn.execute(
            "UPDATE sessions SET updated_at = ? WHERE session_id = ?",
            (time.time(), session_id),
        )
        self._maybe_commit()

    def recent_session_messages(self, *, session_id: str, limit: int = 32) -> list[Message]:
        rows = self._conn.execute(
            "SELECT role, content, tool_calls_json, tool_call_id, name, created_at "
            "FROM session_messages WHERE session_id = ? ORDER BY id DESC LIMIT ?",
            (session_id, limit),
        ).fetchall()
        from ..core.types import Role, ToolCall

        out: list[Message] = []
        for row in reversed(rows):
            tc_raw = row["tool_calls_json"]
            if tc_raw and tc_raw != "[]":
                parsed_tcs = [
                    ToolCall(id=t["id"], name=t["name"], arguments=dict(t.get("arguments", {})))
                    for t in json.loads(tc_raw)
                ]
            else:
                parsed_tcs = []
            out.append(
                Message(
                    role=Role(row["role"]),
                    content=row["content"],
                    tool_calls=parsed_tcs,
                    tool_call_id=row["tool_call_id"],
                    name=row["name"],
                    created_at=float(row["created_at"]),
                )
            )
        return out

    def record_episode(
        self,
        *,
        namespace: str,
        agent_id: str,
        session_id: str,
        kind: str,
        summary: str,
        outcome: str = "",
        lessons: list[str] | None = None,
        confidence: float = 1.0,
        provenance: Provenance | None = None,
    ) -> str:
        eid = new_id("ep")
        now = time.time()
        lessons_json = json.dumps(lessons or [])
        prov_json = json.dumps(provenance.to_dict() if provenance else {"agent_id": agent_id, "session_id": session_id})
        self._conn.execute(
            "INSERT INTO episodes(id, namespace, agent_id, session_id, kind, summary, outcome, lessons_json, confidence, provenance_json, occurred_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (eid, namespace, agent_id, session_id, kind, summary, outcome, lessons_json, confidence, prov_json, now),
        )
        self._conn.execute(
            "INSERT INTO episodes_fts(episode_id, namespace, summary, outcome, lessons_json) VALUES (?, ?, ?, ?, ?)",
            (eid, namespace, summary, outcome, lessons_json),
        )
        self._maybe_commit()
        return eid

    def upsert_entity(
        self,
        *,
        namespace: str,
        name: str,
        entity_type: str = "concept",
        attributes: dict[str, Any] | None = None,
        confidence: float = 1.0,
        provenance: Provenance | None = None,
        resolve_contradictions: bool = True,
    ) -> str:
        now = time.time()
        if resolve_contradictions:
            self._conn.execute(
                "UPDATE entities SET valid_to = ? WHERE namespace = ? AND name = ? AND valid_to IS NULL AND forgotten_at IS NULL",
                (now, namespace, name),
            )
        eid = new_id("ent")
        self._conn.execute(
            "INSERT INTO entities(id, namespace, name, entity_type, attributes_json, confidence, provenance_json, valid_from) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                eid,
                namespace,
                name,
                entity_type,
                json.dumps(attributes or {}),
                confidence,
                json.dumps(provenance.to_dict() if provenance else {}),
                now,
            ),
        )
        self._maybe_commit()
        return eid

    def add_relation(
        self,
        *,
        namespace: str,
        src_id: str,
        rel_type: str,
        dst_id: str,
        attributes: dict[str, Any] | None = None,
        confidence: float = 1.0,
        provenance: Provenance | None = None,
    ) -> str:
        rid = new_id("rel")
        now = time.time()
        self._conn.execute(
            "INSERT INTO relations(id, namespace, src_id, rel_type, dst_id, attributes_json, confidence, provenance_json, valid_from) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                rid,
                namespace,
                src_id,
                rel_type,
                dst_id,
                json.dumps(attributes or {}),
                confidence,
                json.dumps(provenance.to_dict() if provenance else {}),
                now,
            ),
        )
        self._maybe_commit()
        return rid

    def search_episodes(
        self,
        query: str,
        *,
        namespaces: tuple[str, ...],
        limit: int = 8,
    ) -> list[dict[str, Any]]:
        if not namespaces:
            return []
        fts_q = _to_fts_query(query)
        placeholders = ",".join("?" for _ in namespaces)
        if fts_q:
            rows = self._conn.execute(
                f"SELECT e.id, e.namespace, e.kind, e.summary, e.outcome, e.lessons_json, e.confidence, e.occurred_at, bm25(episodes_fts) AS rank "
                f"FROM episodes_fts JOIN episodes e ON episodes_fts.episode_id = e.id "
                f"WHERE episodes_fts MATCH ? AND e.namespace IN ({placeholders}) AND e.forgotten_at IS NULL "
                f"ORDER BY rank ASC, e.occurred_at DESC LIMIT ?",
                (fts_q, *namespaces, limit),
            ).fetchall()
        else:
            rows = self._conn.execute(
                f"SELECT id, namespace, kind, summary, outcome, lessons_json, confidence, occurred_at, 0.0 AS rank "
                f"FROM episodes WHERE namespace IN ({placeholders}) AND forgotten_at IS NULL "
                f"ORDER BY occurred_at DESC LIMIT ?",
                (*namespaces, limit),
            ).fetchall()
        return [dict(r) for r in rows]

    def traverse_graph(
        self,
        seed_query: str,
        *,
        namespaces: tuple[str, ...],
        max_depth: int = 2,
        max_nodes: int = 16,
    ) -> list[dict[str, Any]]:
        if not namespaces:
            return []
        placeholders = ",".join("?" for _ in namespaces)
        tokens = [t.lower() for t in _FTS_TOKEN_RE.findall(seed_query)][:6]
        if not tokens:
            return []

        like_clauses = " OR ".join("LOWER(name) LIKE ?" for _ in tokens)
        params: list[Any] = [*namespaces, *(f"%{t}%" for t in tokens), max_nodes]
        seeds = self._conn.execute(
            f"SELECT id, name, entity_type, attributes_json, confidence FROM entities "
            f"WHERE namespace IN ({placeholders}) AND valid_to IS NULL AND forgotten_at IS NULL "
            f"AND ({like_clauses}) LIMIT ?",
            params,
        ).fetchall()

        visited: set[str] = set()
        queue: deque[tuple[str, int]] = deque()
        facts: list[dict[str, Any]] = []
        name_map: dict[str, str] = {}

        for row in seeds:
            eid = row["id"]
            if eid in visited:
                continue
            visited.add(eid)
            name_map[eid] = row["name"]
            queue.append((eid, 0))
            facts.append(
                {
                    "kind": "entity",
                    "id": eid,
                    "name": row["name"],
                    "type": row["entity_type"],
                    "attrs": json.loads(row["attributes_json"]),
                    "confidence": row["confidence"],
                }
            )

        while queue and len(visited) < max_nodes:
            current_id, depth = queue.popleft()
            if depth >= max_depth:
                continue
            edges = self._conn.execute(
                f"SELECT src_id, rel_type, dst_id, confidence FROM relations "
                f"WHERE namespace IN ({placeholders}) AND valid_to IS NULL AND forgotten_at IS NULL "
                f"AND (src_id = ? OR dst_id = ?)",
                (*namespaces, current_id, current_id),
            ).fetchall()
            for edge in edges:
                other_id = edge["dst_id"] if edge["src_id"] == current_id else edge["src_id"]
                if other_id not in name_map:
                    erow = self._conn.execute(
                        "SELECT id, name, entity_type, attributes_json, confidence FROM entities "
                        "WHERE id = ? AND valid_to IS NULL AND forgotten_at IS NULL",
                        (other_id,),
                    ).fetchone()
                    if erow is None:
                        continue
                    name_map[other_id] = erow["name"]
                facts.append(
                    {
                        "kind": "relation",
                        "src": name_map.get(edge["src_id"], edge["src_id"]),
                        "rel": edge["rel_type"],
                        "dst": name_map.get(edge["dst_id"], edge["dst_id"]),
                        "confidence": edge["confidence"],
                    }
                )
                if other_id not in visited and len(visited) < max_nodes:
                    visited.add(other_id)
                    queue.append((other_id, depth + 1))

        return facts

    def forget(
        self,
        *,
        namespace: str,
        episode_id: str | None = None,
        entity_name: str | None = None,
        hard: bool = False,
    ) -> int:
        """Explicitly forget memories via soft invalidation or hard row + FTS deletion."""
        now = time.time()
        affected = 0
        if episode_id is not None:
            if hard:
                cur = self._conn.execute("DELETE FROM episodes WHERE id = ? AND namespace = ?", (episode_id, namespace))
                self._conn.execute("DELETE FROM episodes_fts WHERE episode_id = ? AND namespace = ?", (episode_id, namespace))
            else:
                cur = self._conn.execute(
                    "UPDATE episodes SET forgotten_at = ? WHERE id = ? AND namespace = ? AND forgotten_at IS NULL",
                    (now, episode_id, namespace),
                )
            affected += cur.rowcount
        if entity_name is not None:
            if hard:
                ids = [
                    r["id"]
                    for r in self._conn.execute(
                        "SELECT id FROM entities WHERE namespace = ? AND name = ?", (namespace, entity_name)
                    ).fetchall()
                ]
                for eid in ids:
                    self._conn.execute("DELETE FROM relations WHERE namespace = ? AND (src_id = ? OR dst_id = ?)", (namespace, eid, eid))
                cur = self._conn.execute("DELETE FROM entities WHERE namespace = ? AND name = ?", (namespace, entity_name))
            else:
                cur = self._conn.execute(
                    "UPDATE entities SET forgotten_at = ?, valid_to = COALESCE(valid_to, ?) "
                    "WHERE namespace = ? AND name = ? AND forgotten_at IS NULL",
                    (now, now, namespace, entity_name),
                )
            affected += cur.rowcount
        self._maybe_commit()
        return affected

    def build_context(
        self,
        query: str,
        *,
        namespaces: tuple[str, ...],
        token_budget: int = 800,
    ) -> tuple[str, dict[str, int]]:
        """L4 retrieval pipeline: episodic FTS5 + graph traversal + token-budgeted packing."""
        episodes = self.search_episodes(query, namespaces=namespaces, limit=6)
        graph_facts = self.traverse_graph(query, namespaces=namespaces, max_depth=2, max_nodes=12)

        lines: list[str] = []
        used = 0
        ep_count = 0
        graph_count = 0

        for fact in graph_facts:
            if fact["kind"] == "entity":
                attrs = json.dumps(fact["attrs"]) if fact["attrs"] else ""
                line = f"- [fact] {fact['name']} ({fact['type']}){(' ' + attrs) if attrs else ''}"
            else:
                line = f"- [rel] {fact['src']} --{fact['rel']}--> {fact['dst']}"
            cost = estimate_tokens(line)
            if used + cost > token_budget:
                break
            lines.append(line)
            used += cost
            graph_count += 1

        for ep in episodes:
            line = f"- [episode:{ep['kind']}] {ep['summary']}"
            if ep["outcome"]:
                line += f" => {ep['outcome'][:160]}"
            cost = estimate_tokens(line)
            if used + cost > token_budget:
                break
            lines.append(line)
            used += cost
            ep_count += 1

        if not lines:
            return "", {"episodes": 0, "graph_facts": 0, "tokens": 0}
        header = "## Recalled Memory"
        return f"{header}\n" + "\n".join(lines), {
            "episodes": ep_count,
            "graph_facts": graph_count,
            "tokens": used,
        }

    def export(self, dest_dir: str | pathlib.Path) -> pathlib.Path:
        """Export full L1-L3 state to a portable versioned directory."""
        out = pathlib.Path(dest_dir)
        out.mkdir(parents=True, exist_ok=True)
        manifest = {"schema_version": SCHEMA_VERSION, "exported_at": time.time()}
        (out / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")

        for table in ("sessions", "session_messages", "episodes", "entities", "relations"):
            rows = self._conn.execute(f"SELECT * FROM {table}").fetchall()
            with (out / f"{table}.jsonl").open("w", encoding="utf-8") as fh:
                for row in rows:
                    fh.write(json.dumps(dict(row)) + "\n")
        return out

    def import_from(self, src_dir: str | pathlib.Path) -> dict[str, int]:
        """Import a portable memory directory into this database."""
        src = pathlib.Path(src_dir)
        manifest = json.loads((src / "manifest.json").read_text(encoding="utf-8"))
        if int(manifest.get("schema_version", 0)) != SCHEMA_VERSION:
            raise ValueError(f"Unsupported memory schema version: {manifest.get('schema_version')}")

        counts: dict[str, int] = {}
        for table in ("sessions", "session_messages", "episodes", "entities", "relations"):
            path = src / f"{table}.jsonl"
            if not path.is_file():
                continue
            n = 0
            with path.open("r", encoding="utf-8") as fh:
                for line in fh:
                    if not line.strip():
                        continue
                    row = json.loads(line)
                    cols = list(row.keys())
                    placeholders = ",".join("?" for _ in cols)
                    col_list = ",".join(cols)
                    self._conn.execute(
                        f"INSERT OR REPLACE INTO {table}({col_list}) VALUES ({placeholders})",
                        [row[c] for c in cols],
                    )
                    if table == "episodes" and row.get("forgotten_at") is None:
                        self._conn.execute(
                            "INSERT INTO episodes_fts(episode_id, namespace, summary, outcome, lessons_json) VALUES (?, ?, ?, ?, ?)",
                            (row["id"], row["namespace"], row["summary"], row["outcome"], row["lessons_json"]),
                        )
                    n += 1
            counts[table] = n
        self._maybe_commit()
        return counts


class ScopedMemoryView:
    """Namespace-isolated memory handle injected into ExecutionContext."""

    __slots__ = ("_manager", "agent_id", "session_id", "namespace", "read_namespaces")

    def __init__(
        self,
        *,
        manager: MemoryManager,
        agent_id: str,
        session_id: str,
        namespace: str,
        read_namespaces: tuple[str, ...],
    ) -> None:
        self._manager = manager
        self.agent_id = agent_id
        self.session_id = session_id
        self.namespace = namespace
        self.read_namespaces = read_namespaces

    def ensure_session(self) -> None:
        self._manager.ensure_session(session_id=self.session_id, agent_id=self.agent_id, namespace=self.namespace)

    def set_session_summary(self, summary: str) -> None:
        self._manager.set_session_summary(session_id=self.session_id, summary=summary)

    def get_session_summary(self) -> str:
        return self._manager.get_session_summary(session_id=self.session_id)

    def append_session_message(self, msg: Message) -> None:
        self._manager.append_session_message(session_id=self.session_id, namespace=self.namespace, msg=msg)

    def recent_session_messages(self, *, limit: int = 32) -> list[Message]:
        return self._manager.recent_session_messages(session_id=self.session_id, limit=limit)

    def record_episode(
        self,
        *,
        kind: str,
        summary: str,
        outcome: str = "",
        lessons: list[str] | None = None,
        run_id: str = "",
        confidence: float = 1.0,
    ) -> str:
        prov = Provenance(agent_id=self.agent_id, session_id=self.session_id, run_id=run_id)
        return self._manager.record_episode(
            namespace=self.namespace,
            agent_id=self.agent_id,
            session_id=self.session_id,
            kind=kind,
            summary=summary,
            outcome=outcome,
            lessons=lessons,
            confidence=confidence,
            provenance=prov,
        )

    def upsert_entity(self, name: str, *, entity_type: str = "concept", attributes: dict[str, Any] | None = None) -> str:
        prov = Provenance(agent_id=self.agent_id, session_id=self.session_id)
        return self._manager.upsert_entity(
            namespace=self.namespace,
            name=name,
            entity_type=entity_type,
            attributes=attributes,
            provenance=prov,
        )

    def add_relation(self, src_id: str, rel_type: str, dst_id: str) -> str:
        prov = Provenance(agent_id=self.agent_id, session_id=self.session_id)
        return self._manager.add_relation(
            namespace=self.namespace,
            src_id=src_id,
            rel_type=rel_type,
            dst_id=dst_id,
            provenance=prov,
        )

    def forget(self, *, episode_id: str | None = None, entity_name: str | None = None, hard: bool = False) -> int:
        return self._manager.forget(namespace=self.namespace, episode_id=episode_id, entity_name=entity_name, hard=hard)

    def build_context(self, query: str, *, token_budget: int = 800) -> tuple[str, dict[str, int]]:
        return self._manager.build_context(query, namespaces=self.read_namespaces, token_budget=token_budget)
