# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/telemetry/resources.py - Zero-dependency process resource usage recorder for `micro-harness`.

"""Zero-dependency process resource usage recorder for `micro-harness`.

Tracks wall time, CPU time (user/system), OS RSS / peak working set (Windows via
`psapi.GetProcessMemoryInfo` / `kernel32.GetProcessTimes`, POSIX via `/proc` or
`resource`), optional `tracemalloc` Python allocations, GC counts, and per-run
LLM metrics (TTFT, tokens/sec, tool calls).

Zero external dependencies (`stdlib` only). Negligible overhead when disabled.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
import gc
import json
import os
import pathlib
import sys
import time
import tracemalloc
from typing import Any

from ..core.events import EventBus
from ..core.types import StreamEvent


# --- Cross-platform OS memory & CPU sampling (zero external deps) ---


def _windows_mem_and_cpu() -> tuple[int, int, float, float]:
    """Return (rss_bytes, peak_rss_bytes, cpu_user_ms, cpu_system_ms) on Windows."""
    import ctypes
    from ctypes import wintypes

    class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
        _fields_ = [
            ("cb", wintypes.DWORD),
            ("PageFaultCount", wintypes.DWORD),
            ("PeakWorkingSetSize", ctypes.c_size_t),
            ("WorkingSetSize", ctypes.c_size_t),
            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
            ("PagefileUsage", ctypes.c_size_t),
            ("PeakPagefileUsage", ctypes.c_size_t),
        ]

    class FILETIME(ctypes.Structure):
        _fields_ = [
            ("dwLowDateTime", wintypes.DWORD),
            ("dwHighDateTime", wintypes.DWORD),
        ]

    def _ft_to_ms(ft: FILETIME) -> float:
        ticks = (ft.dwHighDateTime << 32) | ft.dwLowDateTime
        return ticks / 10_000.0  # 100-ns intervals -> ms

    kernel32 = ctypes.windll.kernel32
    psapi = ctypes.windll.psapi
    kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    psapi.GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD]
    psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
    kernel32.GetProcessTimes.argtypes = [
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
    ]
    kernel32.GetProcessTimes.restype = wintypes.BOOL
    handle = kernel32.GetCurrentProcess()

    rss = 0
    peak_rss = 0
    pmc = PROCESS_MEMORY_COUNTERS()
    pmc.cb = ctypes.sizeof(pmc)
    if psapi.GetProcessMemoryInfo(handle, ctypes.byref(pmc), pmc.cb):
        rss = int(pmc.WorkingSetSize)
        peak_rss = int(pmc.PeakWorkingSetSize)

    creation = FILETIME()
    exit_t = FILETIME()
    kernel_t = FILETIME()
    user_t = FILETIME()
    cpu_user = 0.0
    cpu_sys = 0.0
    if kernel32.GetProcessTimes(
        handle,
        ctypes.byref(creation),
        ctypes.byref(exit_t),
        ctypes.byref(kernel_t),
        ctypes.byref(user_t),
    ):
        cpu_user = _ft_to_ms(user_t)
        cpu_sys = _ft_to_ms(kernel_t)

    return rss, peak_rss, cpu_user, cpu_sys


def _posix_mem_and_cpu() -> tuple[int, int, float, float]:
    """Return (rss_bytes, peak_rss_bytes, cpu_user_ms, cpu_system_ms) on POSIX."""
    import resource

    usage = resource.getrusage(resource.RUSAGE_SELF)
    # Linux reports ru_maxrss in KB; macOS reports bytes.
    scale = 1 if sys.platform == "darwin" else 1024
    peak_rss = int(usage.ru_maxrss * scale)
    rss = peak_rss
    try:
        statm = pathlib.Path("/proc/self/statm").read_text(encoding="ascii").split()
        if len(statm) >= 2:
            rss = int(statm[1]) * os.sysconf("SC_PAGE_SIZE")
    except OSError:
        pass
    cpu_user = usage.ru_utime * 1000.0
    cpu_sys = usage.ru_stime * 1000.0
    return rss, peak_rss, cpu_user, cpu_sys


def _read_os_stats() -> tuple[int, int, float, float]:
    if sys.platform == "win32":
        try:
            return _windows_mem_and_cpu()
        except Exception:
            pass
    else:
        try:
            return _posix_mem_and_cpu()
        except Exception:
            pass
    t = time.process_time() * 1000.0
    return 0, 0, t, 0.0


@dataclass(slots=True)
class ProcessSnapshot:
    wall_ms: float
    cpu_user_ms: float
    cpu_system_ms: float
    rss_bytes: int
    peak_rss_bytes: int
    py_traced_bytes: int = 0
    py_peak_bytes: int = 0
    gc_counts: tuple[int, int, int] = (0, 0, 0)
    timestamp: float = field(default_factory=time.time)

    @property
    def cpu_total_ms(self) -> float:
        return self.cpu_user_ms + self.cpu_system_ms

    @property
    def rss_kb(self) -> float:
        return self.rss_bytes / 1024.0

    @property
    def peak_rss_kb(self) -> float:
        return self.peak_rss_bytes / 1024.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "wall_ms": round(self.wall_ms, 3),
            "cpu_user_ms": round(self.cpu_user_ms, 3),
            "cpu_system_ms": round(self.cpu_system_ms, 3),
            "cpu_total_ms": round(self.cpu_total_ms, 3),
            "rss_bytes": self.rss_bytes,
            "peak_rss_bytes": self.peak_rss_bytes,
            "py_traced_bytes": self.py_traced_bytes,
            "py_peak_bytes": self.py_peak_bytes,
            "gc_counts": list(self.gc_counts),
            "timestamp": self.timestamp,
        }


def sample_process_resources(*, include_tracemalloc: bool = False) -> ProcessSnapshot:
    """Capture an instant snapshot of process CPU, RSS, and optional Python heap."""
    rss, peak_rss, cpu_u, cpu_s = _read_os_stats()
    py_cur = 0
    py_peak = 0
    if include_tracemalloc and tracemalloc.is_tracing():
        py_cur, py_peak = tracemalloc.get_traced_memory()
    return ProcessSnapshot(
        wall_ms=time.perf_counter() * 1000.0,
        cpu_user_ms=cpu_u,
        cpu_system_ms=cpu_s,
        rss_bytes=rss,
        peak_rss_bytes=peak_rss,
        py_traced_bytes=py_cur,
        py_peak_bytes=py_peak,
        gc_counts=gc.get_count(),
    )


@dataclass(slots=True)
class ResourceRecord:
    """One measured operation or agent run."""

    name: str
    run_id: str = ""
    session_id: str = ""
    status: str = "ok"
    wall_ms: float = 0.0
    cpu_ms: float = 0.0
    rss_kb: float = 0.0
    rss_delta_kb: float = 0.0
    peak_rss_kb: float = 0.0
    py_delta_kb: float = 0.0
    py_peak_kb: float = 0.0
    ttft_ms: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    cached_tokens: int = 0
    tokens_per_sec: float = 0.0
    tool_calls: int = 0
    timestamp: float = field(default_factory=time.time)
    meta: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "run_id": self.run_id,
            "session_id": self.session_id,
            "status": self.status,
            "wall_ms": round(self.wall_ms, 2),
            "cpu_ms": round(self.cpu_ms, 2),
            "rss_kb": round(self.rss_kb, 1),
            "rss_delta_kb": round(self.rss_delta_kb, 1),
            "peak_rss_kb": round(self.peak_rss_kb, 1),
            "py_delta_kb": round(self.py_delta_kb, 1),
            "py_peak_kb": round(self.py_peak_kb, 1),
            "ttft_ms": round(self.ttft_ms, 2),
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "total_tokens": self.total_tokens,
            "cached_tokens": self.cached_tokens,
            "tokens_per_sec": round(self.tokens_per_sec, 2),
            "tool_calls": self.tool_calls,
            "timestamp": self.timestamp,
            "meta": self.meta,
        }


class ResourceSpan:
    """Context manager measuring CPU, wall, RSS, and optional Python heap deltas."""

    __slots__ = ("name", "recorder", "track_python_alloc", "_started_tm", "_start", "record", "meta")

    def __init__(
        self,
        name: str,
        *,
        recorder: ResourceRecorder | None = None,
        track_python_alloc: bool = False,
        meta: dict[str, Any] | None = None,
    ) -> None:
        self.name = name
        self.recorder = recorder
        self.track_python_alloc = track_python_alloc
        self.meta = meta or {}
        self._started_tm = False
        self._start: ProcessSnapshot | None = None
        self.record: ResourceRecord | None = None

    def __enter__(self) -> ResourceSpan:
        if self.track_python_alloc and not tracemalloc.is_tracing():
            tracemalloc.start()
            self._started_tm = True
        elif self.track_python_alloc and tracemalloc.is_tracing():
            tracemalloc.reset_peak()
        self._start = sample_process_resources(include_tracemalloc=self.track_python_alloc)
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        end = sample_process_resources(include_tracemalloc=self.track_python_alloc)
        if self._started_tm:
            tracemalloc.stop()
            self._started_tm = False
        start = self._start or end
        rec = ResourceRecord(
            name=self.name,
            status="error" if exc_type is not None else "ok",
            wall_ms=max(0.0, end.wall_ms - start.wall_ms),
            cpu_ms=max(0.0, end.cpu_total_ms - start.cpu_total_ms),
            rss_kb=end.rss_kb,
            rss_delta_kb=(end.rss_bytes - start.rss_bytes) / 1024.0,
            peak_rss_kb=end.peak_rss_kb,
            py_delta_kb=(end.py_traced_bytes - start.py_traced_bytes) / 1024.0,
            py_peak_kb=end.py_peak_bytes / 1024.0,
            meta=dict(self.meta),
        )
        self.record = rec
        if self.recorder is not None:
            self.recorder.add(rec)


@dataclass(slots=True)
class _ActiveRun:
    run_id: str
    session_id: str
    start: ProcessSnapshot
    ttft_ms: float | None = None
    tool_calls: int = 0


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    idx = min(len(s) - 1, max(0, int(round((pct / 100.0) * (len(s) - 1)))))
    return s[idx]


class ResourceRecorder:
    """Bounded resource-usage recorder with EventBus attachment and JSONL export."""

    def __init__(
        self,
        *,
        enabled: bool = True,
        max_records: int = 1024,
        track_python_alloc: bool = False,
        jsonl_path: str | pathlib.Path | None = None,
    ) -> None:
        self.enabled = bool(enabled)
        self.track_python_alloc = bool(track_python_alloc)
        self._records: deque[ResourceRecord] = deque(maxlen=max_records)
        self._active: dict[str, _ActiveRun] = {}
        self._jsonl_path = pathlib.Path(jsonl_path) if jsonl_path else None

    @property
    def records(self) -> list[ResourceRecord]:
        return list(self._records)

    def clear(self) -> None:
        self._records.clear()
        self._active.clear()

    def span(self, name: str, *, track_python_alloc: bool | None = None, meta: dict[str, Any] | None = None) -> ResourceSpan:
        use_tm = self.track_python_alloc if track_python_alloc is None else track_python_alloc
        return ResourceSpan(name, recorder=self if self.enabled else None, track_python_alloc=use_tm, meta=meta)

    def add(self, record: ResourceRecord) -> None:
        if not self.enabled:
            return
        self._records.append(record)
        if self._jsonl_path is not None:
            self._append_jsonl(record)

    def _append_jsonl(self, record: ResourceRecord) -> None:
        assert self._jsonl_path is not None
        self._jsonl_path.parent.mkdir(parents=True, exist_ok=True)
        with self._jsonl_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record.to_dict(), ensure_ascii=False) + "\n")

    def write_jsonl(self, path: str | pathlib.Path) -> int:
        target = pathlib.Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("w", encoding="utf-8") as fh:
            for rec in self._records:
                fh.write(json.dumps(rec.to_dict(), ensure_ascii=False) + "\n")
        return len(self._records)

    def attach(self, event_bus: EventBus) -> Callable[[], None]:
        """Subscribe to a Runtime `EventBus` and return an unsubscribe disposer."""
        if not self.enabled:
            return lambda: None

        def _on_event(ev: StreamEvent) -> None:
            self.handle_event(ev)

        return event_bus.subscribe(_on_event)

    def handle_event(self, ev: StreamEvent) -> None:
        if not self.enabled:
            return
        etype = ev.type
        rid = ev.run_id
        if etype == "run.start" and rid:
            self._active[rid] = _ActiveRun(
                run_id=rid,
                session_id=ev.session_id,
                start=sample_process_resources(include_tracemalloc=self.track_python_alloc),
            )
            return

        active = self._active.get(rid)
        if active is None:
            return

        if etype in ("thinking.delta", "token.delta") and active.ttft_ms is None:
            active.ttft_ms = max(0.0, time.perf_counter() * 1000.0 - active.start.wall_ms)
        elif etype == "tool.call":
            active.tool_calls += 1
        elif etype == "run.end":
            end = sample_process_resources(include_tracemalloc=self.track_python_alloc)
            usage = ev.data.get("usage") if isinstance(ev.data, dict) else {}
            if not isinstance(usage, dict):
                usage = {}
            wall_ms = max(0.0, end.wall_ms - active.start.wall_ms)
            out_tok = int(usage.get("output_tokens", 0) or 0)
            tok_per_sec = (out_tok / (wall_ms / 1000.0)) if wall_ms > 0 and out_tok > 0 else 0.0
            rec = ResourceRecord(
                name="agent.run",
                run_id=rid,
                session_id=active.session_id,
                status=str(ev.data.get("status", "completed")) if isinstance(ev.data, dict) else "completed",
                wall_ms=wall_ms,
                cpu_ms=max(0.0, end.cpu_total_ms - active.start.cpu_total_ms),
                rss_kb=end.rss_kb,
                rss_delta_kb=(end.rss_bytes - active.start.rss_bytes) / 1024.0,
                peak_rss_kb=end.peak_rss_kb,
                py_delta_kb=(end.py_traced_bytes - active.start.py_traced_bytes) / 1024.0,
                py_peak_kb=end.py_peak_bytes / 1024.0,
                ttft_ms=active.ttft_ms or 0.0,
                input_tokens=int(usage.get("input_tokens", 0) or 0),
                output_tokens=out_tok,
                total_tokens=int(usage.get("total_tokens", 0) or 0),
                cached_tokens=int(usage.get("cached_tokens", 0) or 0),
                tokens_per_sec=tok_per_sec,
                tool_calls=active.tool_calls,
            )
            self._active.pop(rid, None)
            self.add(rec)

    def summary(self) -> dict[str, Any]:
        """Aggregate summary statistics across recorded spans/runs."""
        recs = list(self._records)
        if not recs:
            return {"count": 0}
        walls = [r.wall_ms for r in recs]
        cpus = [r.cpu_ms for r in recs]
        rss_vals = [r.rss_kb for r in recs]
        peak_rss = max((r.peak_rss_kb for r in recs), default=0.0)
        ttfts = [r.ttft_ms for r in recs if r.ttft_ms > 0]
        tps = [r.tokens_per_sec for r in recs if r.tokens_per_sec > 0]
        return {
            "count": len(recs),
            "wall_ms": {
                "avg": round(sum(walls) / len(walls), 2),
                "p50": round(_percentile(walls, 50), 2),
                "p95": round(_percentile(walls, 95), 2),
                "max": round(max(walls), 2),
            },
            "cpu_ms": {
                "avg": round(sum(cpus) / len(cpus), 2),
                "total": round(sum(cpus), 2),
                "max": round(max(cpus), 2),
            },
            "rss_kb": {
                "last": round(rss_vals[-1], 1),
                "max": round(max(rss_vals), 1),
                "peak_working_set": round(peak_rss, 1),
            },
            "ttft_ms_avg": round(sum(ttfts) / len(ttfts), 2) if ttfts else 0.0,
            "tokens_per_sec_avg": round(sum(tps) / len(tps), 2) if tps else 0.0,
            "total_tokens": sum(r.total_tokens for r in recs),
            "total_tool_calls": sum(r.tool_calls for r in recs),
        }

    def to_markdown(self) -> str:
        """Render a compact Markdown benchmark table for `benchmark.md`."""
        lines = [
            "| Name | Status | Wall (ms) | CPU (ms) | RSS (KB) | RSS Δ (KB) | Peak Py (KB) | TTFT (ms) | Tok/s | Tools |",
            "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
        for r in self._records:
            lines.append(
                f"| `{r.name}` | `{r.status}` | {r.wall_ms:.2f} | {r.cpu_ms:.2f} | "
                f"{r.rss_kb:.1f} | {r.rss_delta_kb:+.1f} | {r.py_peak_kb:.1f} | "
                f"{r.ttft_ms:.1f} | {r.tokens_per_sec:.1f} | {r.tool_calls} |"
            )
        return "\n".join(lines)
