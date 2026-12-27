# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/services/automations.py - OpenCode-inspired scheduled automations (at / every / cron).

"""Zero-dependency scheduled automations modeled after OpenCode `automation`.

Supports:
- Triggers: `every` ("30s", "5m", "1 hour"), `at` ("in 20 minutes", ISO-8601),
  and 5-field `cron` ("0 9 * * 1-5").
- Actions: `prompt` (runs an agent turn) and `shell` (runs a bounded command).
- Lifecycle: `create`, `list`, `get`, `pause`, `resume`, `delete`, `run_now`.
- Persists cleanly to `<storage>/automations.json`.
- Headless-safe: `Runtime(..., enable_automations=False)` adds zero overhead and
  spawns zero background tasks unless explicitly enabled and started.
"""

from __future__ import annotations

import asyncio
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
import json
import pathlib
import re
import time
from typing import Any

from ..tools.base import ToolSpec, tool as make_tool
from ..core.events import EventBus
from ..core.types import StreamEvent, new_id

_DUR_RE = re.compile(
    r"^\s*(?:in\s+)?(\d+(?:\.\d+)?)\s*(s|sec|secs|second|seconds|m|min|mins|minute|minutes|h|hr|hrs|hour|hours|d|day|days)\s*$",
    re.I,
)


def parse_duration_seconds(raw: str) -> float:
    """Parse human durations like '30s', '5m', '1 hour', 'in 20 minutes'."""
    m = _DUR_RE.match(str(raw or ""))
    if not m:
        raise ValueError(f"Invalid duration: {raw!r} (examples: '30s', '5m', '1 hour', 'in 20 minutes')")
    val = float(m.group(1))
    unit = m.group(2).lower()
    if unit.startswith("s"):
        return max(1.0, val)
    if unit.startswith("m"):
        return max(1.0, val * 60.0)
    if unit.startswith("h"):
        return max(1.0, val * 3600.0)
    return max(1.0, val * 86400.0)


def _match_cron_field(expr: str, value: int, lo: int, hi: int) -> bool:
    for part in expr.split(","):
        part = part.strip()
        if not part:
            continue
        step = 1
        if "/" in part:
            part, step_s = part.split("/", 1)
            step = max(1, int(step_s))
        if part == "*":
            if (value - lo) % step == 0:
                return True
            continue
        if "-" in part:
            a_s, b_s = part.split("-", 1)
            a, b = int(a_s), int(b_s)
            if a <= value <= b and (value - a) % step == 0:
                return True
            continue
        if int(part) == value:
            return True
    return False


def next_cron_timestamp(expr: str, *, after_ts: float | None = None) -> float:
    """Compute the next matching Unix timestamp for a 5-field cron expression."""
    fields = expr.strip().split()
    if len(fields) != 5:
        raise ValueError(f"Cron expression must have 5 fields (min hour dom mon dow), got {expr!r}")
    f_min, f_hour, f_dom, f_mon, f_dow = fields
    base = datetime.fromtimestamp(after_ts if after_ts is not None else time.time()).replace(second=0, microsecond=0)
    cur = base + timedelta(minutes=1)
    # Search up to 366 days ahead
    for _ in range(366 * 24 * 60):
        # Convert Python weekday (Mon=0..Sun=6) to cron dow (Sun=0..Sat=6)
        cron_dow = (cur.weekday() + 1) % 7
        if (
            _match_cron_field(f_mon, cur.month, 1, 12)
            and _match_cron_field(f_dom, cur.day, 1, 31)
            and _match_cron_field(f_dow, cron_dow, 0, 6)
            and _match_cron_field(f_hour, cur.hour, 0, 23)
            and _match_cron_field(f_min, cur.minute, 0, 59)
        ):
            return cur.timestamp()
        cur += timedelta(minutes=1)
    raise ValueError(f"Could not resolve next run time for cron {expr!r}")


def _extract_duration_str(trigger: dict[str, Any], primary_key: str) -> str:
    """Extract duration string from primary key or forgiving aliases (interval/duration/delay/seconds/minutes/hours)."""
    for key in (primary_key, "interval", "duration", "delay", "in"):
        val = trigger.get(key)
        if val is not None and str(val).strip():
            return str(val).strip()
    if trigger.get("seconds") is not None:
        return f"{trigger['seconds']}s"
    if trigger.get("minutes") is not None:
        return f"{trigger['minutes']}m"
    if trigger.get("hours") is not None:
        return f"{trigger['hours']}h"
    return ""


def normalize_trigger(trigger: dict[str, Any]) -> dict[str, Any]:
    """Normalize forgiving trigger aliases into canonical every | at | cron form."""
    out = dict(trigger)
    ttype = str(out.get("type") or "").strip().lower()
    if ttype in ("delay", "once", "in", "one-time", "onetime", "timer"):
        ttype = "at"
        out["type"] = "at"
    elif ttype in ("interval", "repeat", "recurring"):
        ttype = "every"
        out["type"] = "every"
    if ttype == "every" and not str(out.get("every") or "").strip():
        dur = _extract_duration_str(out, "every")
        if dur:
            out["every"] = dur
    elif ttype == "at" and not str(out.get("at") or "").strip():
        dur = _extract_duration_str(out, "at")
        if dur:
            out["at"] = dur if dur.lower().startswith("in ") else f"in {dur}"
    elif ttype == "cron" and not str(out.get("cron") or "").strip():
        for k in ("expr", "expression", "schedule"):
            if out.get(k):
                out["cron"] = str(out[k]).strip()
                break
    return out


def normalize_action(action: dict[str, Any]) -> dict[str, Any]:
    """Normalize forgiving action aliases (message/send_message/remind -> prompt)."""
    out = dict(action)
    atype = str(out.get("type") or "").strip().lower()
    if atype in ("send_message", "message", "notify", "remind", "reminder", ""):
        out["type"] = "prompt"
        atype = "prompt"
    if atype == "prompt" and not str(out.get("prompt") or "").strip():
        for k in ("message", "text", "content", "reminder"):
            if out.get(k):
                out["prompt"] = str(out[k]).strip()
                break
    elif atype == "shell" and not str(out.get("command") or "").strip():
        for k in ("cmd", "script"):
            if out.get(k):
                out["command"] = str(out[k]).strip()
                break
    return out


def compute_next_due(trigger: dict[str, Any], *, now_ts: float | None = None) -> float | None:
    now = now_ts if now_ts is not None else time.time()
    norm = normalize_trigger(trigger)
    ttype = str(norm.get("type") or "").lower()
    if ttype == "every":
        secs = parse_duration_seconds(str(norm.get("every") or ""))
        return now + secs
    if ttype == "at":
        raw_at = str(norm.get("at") or "").strip()
        if raw_at.lower().startswith("in "):
            return now + parse_duration_seconds(raw_at)
        try:
            # Also accept bare duration strings like '2m' or '120s'
            secs = parse_duration_seconds(raw_at)
            return now + secs
        except ValueError:
            pass
        try:
            dt = datetime.fromisoformat(raw_at.replace("Z", "+00:00"))
            return dt.timestamp()
        except ValueError as exc:
            raise ValueError(f"Invalid 'at' trigger value: {raw_at!r} (examples: 'in 2 minutes', '5m', '2026-12-26T21:00:00')") from exc
    if ttype == "cron":
        return next_cron_timestamp(str(norm.get("cron") or ""), after_ts=now)
    raise ValueError(f"Unsupported trigger type: {ttype!r} (use every | at | cron)")


@dataclass(slots=True)
class AutomationRecord:
    id: str
    name: str
    trigger: dict[str, Any]
    action: dict[str, Any]
    session_id: str = ""
    status: str = "active"  # active | paused | done | failed
    next_due_at: float | None = None
    run_count: int = 0
    last_run_at: float | None = None
    last_outcome: str = ""
    last_output: str = ""
    running: bool = False
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class AutomationManager:
    """Manages persistent OpenCode-style automations with an optional asyncio ticker."""

    def __init__(
        self,
        storage_dir: str | pathlib.Path | None = None,
        *,
        event_bus: EventBus | None = None,
    ) -> None:
        self._path = (pathlib.Path(storage_dir) / "automations.json") if storage_dir else None
        self._event_bus = event_bus
        self._items: dict[str, AutomationRecord] = {}
        self._tick_task: asyncio.Task[None] | None = None
        self._load()

    def _load(self) -> None:
        if self._path is None or not self._path.is_file():
            return
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except Exception:
            return
        for row in raw if isinstance(raw, list) else raw.get("data", []):
            if isinstance(row, dict) and row.get("id"):
                rec = AutomationRecord(**{k: v for k, v in row.items() if k in AutomationRecord.__slots__})
                rec.running = False
                self._items[rec.id] = rec

    def _save(self) -> None:
        if self._path is None:
            return
        self._path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"data": [r.to_dict() for r in self._items.values()]}
        self._path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    async def _emit(self, etype: str, rec: AutomationRecord) -> None:
        if self._event_bus is None:
            return
        await self._event_bus.emit(
            StreamEvent(
                type=etype,
                run_id=rec.id,
                agent_id="automation",
                session_id=rec.session_id or "automation",
                data=rec.to_dict(),
                durable=True,
            )
        )

    def list(self) -> list[AutomationRecord]:
        return sorted(self._items.values(), key=lambda r: r.created_at)

    def get(self, automation_id: str) -> AutomationRecord | None:
        return self._items.get(automation_id)

    def create(
        self,
        *,
        name: str,
        trigger: dict[str, Any],
        action: dict[str, Any],
        session_id: str = "",
    ) -> AutomationRecord:
        norm_trigger = normalize_trigger(trigger)
        norm_action = normalize_action(action)
        atype = str(norm_action.get("type") or "").lower()
        if atype not in ("prompt", "shell"):
            raise ValueError(f"Unsupported action type: {atype!r} (use prompt | shell)")
        if atype == "prompt" and not str(norm_action.get("prompt") or "").strip():
            raise ValueError("prompt action requires non-empty 'prompt'")
        if atype == "shell" and not str(norm_action.get("command") or "").strip():
            raise ValueError("shell action requires non-empty 'command'")
        next_due = compute_next_due(norm_trigger)
        now = time.time()
        rec = AutomationRecord(
            id=new_id("auto"),
            name=str(name or "Untitled automation").strip(),
            trigger=norm_trigger,
            action=norm_action,
            session_id=session_id,
            status="active",
            next_due_at=next_due,
            created_at=now,
            updated_at=now,
        )
        self._items[rec.id] = rec
        self._save()
        return rec

    def pause(self, automation_id: str) -> AutomationRecord:
        rec = self._items.get(automation_id)
        if rec is None:
            raise KeyError(f"Automation not found: {automation_id}")
        rec.status = "paused"
        rec.updated_at = time.time()
        self._save()
        return rec

    def resume(self, automation_id: str) -> AutomationRecord:
        rec = self._items.get(automation_id)
        if rec is None:
            raise KeyError(f"Automation not found: {automation_id}")
        rec.status = "active"
        ttype = str(rec.trigger.get("type") or "").lower()
        if ttype != "at" or rec.next_due_at is None:
            rec.next_due_at = compute_next_due(rec.trigger)
        rec.updated_at = time.time()
        self._save()
        return rec

    def delete(self, automation_id: str) -> bool:
        if automation_id not in self._items:
            return False
        del self._items[automation_id]
        self._save()
        return True

    async def execute_one(
        self,
        automation_id: str,
        *,
        runtime: Any,
        agent: Any | None = None,
        reschedule: bool = True,
    ) -> AutomationRecord:
        rec = self._items.get(automation_id)
        if rec is None:
            raise KeyError(f"Automation not found: {automation_id}")
        rec.running = True
        rec.last_run_at = time.time()
        await self._emit("automation.triggered", rec)
        try:
            atype = str(rec.action.get("type") or "").lower()
            if atype == "shell":
                from ..tools.shell import make_shell_tool

                sh = make_shell_tool(runtime._workspace_root)
                out = await sh.fn(command=str(rec.action["command"]))
                rec.last_output = str(out)[:2000]
                rec.last_outcome = "ok"
            else:
                target_agent = agent
                if target_agent is None and runtime._agents:
                    target_agent = next(iter(runtime._agents.values()))
                if target_agent is None:
                    raise RuntimeError("No agent attached to run prompt automation")
                sid = rec.session_id or f"auto_{rec.id}"
                res = await runtime.run(target_agent, str(rec.action["prompt"]), session_id=sid)
                rec.last_output = str(res.output)[:2000]
                rec.last_outcome = str(res.status)
            rec.run_count += 1
        except Exception as exc:
            rec.last_outcome = "error"
            rec.last_output = str(exc)[:1000]
        finally:
            rec.running = False
            rec.updated_at = time.time()
            if reschedule:
                ttype = str(rec.trigger.get("type") or "").lower()
                if ttype == "at":
                    rec.status = "done"
                    rec.next_due_at = None
                elif rec.status == "active":
                    rec.next_due_at = compute_next_due(rec.trigger, now_ts=time.time())
            self._save()
            await self._emit("automation.updated", rec)
        return rec

    async def start(self, runtime: Any, *, agent: Any | None = None, poll_seconds: float = 1.0) -> None:
        if self._tick_task is not None and not self._tick_task.done():
            return

        async def _loop() -> None:
            while True:
                now = time.time()
                due = [
                    r.id
                    for r in self._items.values()
                    if r.status == "active" and not r.running and r.next_due_at is not None and r.next_due_at <= now
                ]
                for aid in due:
                    await self.execute_one(aid, runtime=runtime, agent=agent, reschedule=True)
                await asyncio.sleep(poll_seconds)

        self._tick_task = asyncio.create_task(_loop())

    async def stop(self) -> None:
        if self._tick_task is not None:
            self._tick_task.cancel()
            try:
                await self._tick_task
            except asyncio.CancelledError:
                pass
            self._tick_task = None

    def tools(self, *, runtime: Any, session_id: str = "", agent: Any | None = None) -> tuple[ToolSpec, ...]:
        """Expose a single unified automation management tool (saves 5 schemas per turn)."""
        mgr = self

        @make_tool
        async def automation(
            action: str = "list",
            automation_id: str = "",
            name: str = "",
            schedule: str = "",
            prompt: str = "",
            recurring: bool = False,
            trigger_json: str = "",
            action_json: str = "",
        ) -> str:
            """Manage scheduled automations: list, create, pause, resume, delete, or run_now.

            For action='create', pass EITHER simple flat fields:
              - name: short label (e.g. 'drink water reminder')
              - schedule: 'in 2 minutes' | '5m' | '0 9 * * *' (5-field cron)
              - prompt: message/task to run when triggered
              - recurring: false (default one-shot) or true (repeats every `schedule`)
            OR explicit JSON strings:
              - trigger_json: '{"type":"at","at":"in 2 minutes"}' | '{"type":"every","every":"5m"}' | '{"type":"cron","cron":"*/5 * * * *"}'
              - action_json: '{"type":"prompt","prompt":"..."}' | '{"type":"shell","command":"..."}'
            """
            act = (action or "list").strip().lower()
            try:
                if act == "list":
                    return json.dumps({"data": [r.to_dict() for r in mgr.list()]})
                if act == "create":
                    if trigger_json.strip():
                        trig = json.loads(trigger_json)
                    elif schedule.strip():
                        sched = schedule.strip()
                        if len(sched.split()) == 5 and not sched.lower().startswith(("in ", "every ")):
                            trig = {"type": "cron", "cron": sched}
                        elif recurring or sched.lower().startswith("every "):
                            trig = {"type": "every", "every": sched[6:].strip() if sched.lower().startswith("every ") else sched}
                        else:
                            trig = {"type": "at", "at": sched if sched.lower().startswith("in ") else f"in {sched}"}
                    else:
                        return "ERROR: create requires `schedule` (e.g. 'in 2 minutes' or '5m') or `trigger_json`"

                    if action_json.strip():
                        act_obj = json.loads(action_json)
                    elif prompt.strip():
                        act_obj = {"type": "prompt", "prompt": prompt.strip()}
                    else:
                        return "ERROR: create requires `prompt` or `action_json`"

                    rec = mgr.create(
                        name=name or (prompt[:40] if prompt else "Scheduled automation"),
                        trigger=trig,
                        action=act_obj,
                        session_id=session_id,
                    )
                    return json.dumps(rec.to_dict())
                if act == "pause":
                    return json.dumps(mgr.pause(automation_id).to_dict())
                if act == "resume":
                    return json.dumps(mgr.resume(automation_id).to_dict())
                if act == "delete":
                    return json.dumps({"deleted": mgr.delete(automation_id), "id": automation_id})
                if act == "run_now":
                    rec = await mgr.execute_one(automation_id, runtime=runtime, agent=agent, reschedule=False)
                    return json.dumps(rec.to_dict())
                return "ERROR: action must be list|create|pause|resume|delete|run_now"
            except Exception as exc:
                return f"ERROR: {exc}"

        return (automation,)

    def cron_tools(self, *, runtime: Any, session_id: str = "", agent: Any | None = None) -> tuple[ToolSpec, ...]:
        """Expose deferred CronCreate / CronList / CronDelete tools backed by this manager."""
        mgr = self

        async def cron_create(
            cron: str,
            prompt: str,
            recurring: bool = True,
            durable: bool = False,
        ) -> str:
            """Schedule a recurring or one-shot 5-field cron prompt (exact CronCreate semantics)."""
            if len(mgr.list()) >= 50:
                return "ERROR: Too many scheduled jobs (max 50). Cancel one first."
            try:
                trig = {"type": "cron", "cron": cron.strip()} if recurring else {"type": "cron", "cron": cron.strip(), "one_shot": True}
                rec = mgr.create(
                    name=f"cron: {prompt.strip()[:36]}",
                    trigger=trig,
                    action={"type": "prompt", "prompt": prompt.strip()},
                    session_id=session_id,
                )
            except Exception as exc:
                return f"ERROR: {exc}"
            where = "Persisted to automations.json" if durable else "Active for this session"
            if recurring:
                return f"Scheduled recurring job {rec.id} ({cron.strip()}). {where}. Use cron_delete to cancel sooner."
            return f"Scheduled one-shot task {rec.id} ({cron.strip()}). {where}. It will fire once then auto-delete."

        async def cron_list() -> str:
            """List all scheduled cron/automation jobs."""
            items = [r.to_dict() for r in mgr.list()]
            return json.dumps({"jobs": items, "count": len(items)})

        async def cron_delete(id: str) -> str:
            """Cancel and delete a scheduled job by ID."""
            ok = mgr.delete((id or "").strip())
            return json.dumps({"deleted": ok, "id": id})

        return (
            ToolSpec(
                name="cron_create",
                fn=cron_create,
                description='Schedule a 5-field local-time cron prompt ("M H DoM Mon DoW", e.g. "*/5 * * * *"). Use recurring=false for one-shot reminders.',
                parameters={
                    "type": "object",
                    "properties": {
                        "cron": {"type": "string", "description": "Standard 5-field cron expression in local time."},
                        "prompt": {"type": "string", "description": "The prompt to run at each fire time."},
                        "recurring": {"type": "boolean", "description": "true (default) repeats; false fires once."},
                        "durable": {"type": "boolean", "description": "Persist across restarts."},
                    },
                    "required": ["cron", "prompt"],
                },
                access="write",
                defer_loading=True,
            ),
            ToolSpec(
                name="cron_list",
                fn=cron_list,
                description="List all active scheduled cron jobs.",
                parameters={"type": "object", "properties": {}, "required": []},
                access="read",
                defer_loading=True,
            ),
            ToolSpec(
                name="cron_delete",
                fn=cron_delete,
                description="Cancel and remove a scheduled cron job by ID.",
                parameters={
                    "type": "object",
                    "properties": {"id": {"type": "string", "description": "Job ID returned by cron_create."}},
                    "required": ["id"],
                },
                access="write",
                defer_loading=True,
            ),
        )
