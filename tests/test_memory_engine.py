# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: tests/test_memory_engine.py - Tests/benchmark module (tests/test_memory_engine.py).

from __future__ import annotations

import pathlib

from harness.core.types import Message, Role
from harness.memory import MemoryManager


def test_memory_layers_graph_forgetting_isolation_and_portability(tmp_path: pathlib.Path) -> None:
    mm = MemoryManager(tmp_path / "mem.db")
    alice = mm.scope(agent_id="alice", session_id="s1")
    bob = mm.scope(agent_id="bob", session_id="s2")

    alice.ensure_session()
    alice.append_session_message(Message(role=Role.USER, content="I prefer Rust for systems."))
    assert len(alice.recent_session_messages()) == 1

    # L2 episodic + FTS5
    ep_id = alice.record_episode(
        kind="decision",
        summary="Chose Rust async runtime Tokio",
        outcome="Low latency achieved",
    )

    # L3 knowledge graph + temporal contradiction resolution
    e_rust_v1 = alice.upsert_entity("Rust", entity_type="language", attributes={"edition": "2021"})
    e_rust_v2 = alice.upsert_entity("Rust", entity_type="language", attributes={"edition": "2024"})
    e_tokio = alice.upsert_entity("Tokio", entity_type="library")
    alice.add_relation(e_rust_v2, "USES", e_tokio)
    assert e_rust_v1 != e_rust_v2

    # L4 recall sees latest edition + relation + episode
    ctx, stats = alice.build_context("Rust Tokio edition", token_budget=500)
    assert "2024" in ctx
    assert "2021" not in ctx
    assert "USES" in ctx
    assert "Tokio" in ctx
    assert stats["episodes"] >= 1
    assert stats["graph_facts"] >= 1

    # Isolation: bob cannot see alice's private namespace
    bob_ctx, bob_stats = bob.build_context("Rust Tokio", token_budget=500)
    assert bob_ctx == ""
    assert bob_stats["episodes"] == 0

    # Portability export -> import into fresh MemoryManager
    export_dir = tmp_path / "export"
    mm.export(export_dir)
    mm2 = MemoryManager(tmp_path / "mem2.db")
    counts = mm2.import_from(export_dir)
    assert counts["episodes"] == 1
    assert counts["entities"] == 3
    alice2 = mm2.scope(agent_id="alice", session_id="s1")
    ctx2, _ = alice2.build_context("Rust Tokio", token_budget=500)
    assert "2024" in ctx2

    # Explicit forgetting (soft + hard)
    assert alice.forget(episode_id=ep_id, hard=False) == 1
    ctx_after_forget, stats_after = alice.build_context("Tokio", token_budget=500)
    assert stats_after["episodes"] == 0

    assert alice.forget(entity_name="Rust", hard=True) >= 1
    mm.close()
    mm2.close()
