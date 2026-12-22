# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/core/jobs.py - Lightweight async background job manager (adapted from deepseek-harness packages/jobs).

"""Lightweight async background job manager (adapted from deepseek-harness packages/jobs)."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
import time
from typing import Any

from .events import EventBus
from .types import StreamEvent, new_id


@dataclass(slots=True)
class JobRecord:
    id: str
    name: str
    status: str = "running"  # "running" | "completed" | "failed" | "cancelled"
    result: Any = None
    error: str | None = None
    started_at: float = field(default_factory=time.time)
    finished_at: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "status": self.status,
            "error": self.error,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
        }


class JobManager:
    """Tracks bounded async background jobs with start/status/cancel lifecycle."""

    def __init__(self, event_bus: EventBus | None = None) -> None:
        self._event_bus = event_bus
        self._jobs: dict[str, JobRecord] = {}
        self._tasks: dict[str, asyncio.Task[None]] = {}

    async def _emit(self, rec: JobRecord) -> None:
        if self._event_bus is not None:
            await self._event_bus.emit(
                StreamEvent(
                    type="job.updated",
                    run_id="jobs",
                    agent_id="jobs",
                    session_id="jobs",
                    data=rec.to_dict(),
                    durable=False,
                )
            )

    async def start(self, name: str, coro_factory: Callable[[], Awaitable[Any]], *, job_id: str | None = None) -> JobRecord:
        jid = job_id or new_id("job")
        rec = JobRecord(id=jid, name=name)
        self._jobs[jid] = rec
        await self._emit(rec)

        async def _runner() -> None:
            try:
                rec.result = await coro_factory()
                rec.status = "completed"
            except asyncio.CancelledError:
                rec.status = "cancelled"
                raise
            except Exception as exc:
                rec.status = "failed"
                rec.error = str(exc)
            finally:
                rec.finished_at = time.time()
                self._tasks.pop(jid, None)
                await self._emit(rec)

        self._tasks[jid] = asyncio.create_task(_runner())
        return rec

    def get(self, job_id: str) -> JobRecord | None:
        return self._jobs.get(job_id)

    def list(self) -> list[JobRecord]:
        return list(self._jobs.values())

    def cancel(self, job_id: str) -> bool:
        task = self._tasks.get(job_id)
        if task is None or task.done():
            return False
        rec = self._jobs.get(job_id)
        if rec is not None and rec.status == "running":
            rec.status = "cancelled"
            rec.finished_at = time.time()
        task.cancel()
        return True

    async def wait(self, job_id: str, timeout: float | None = None) -> JobRecord | None:
        task = self._tasks.get(job_id)
        if task is not None:
            try:
                await asyncio.wait_for(asyncio.shield(task), timeout=timeout)
            except (asyncio.CancelledError, Exception):
                pass
        return self._jobs.get(job_id)
