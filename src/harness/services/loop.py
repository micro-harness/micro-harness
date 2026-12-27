# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/services/loop.py - `/loop` recurring prompt & command scheduler.

"""`/loop` recurring prompt/command scheduler with exact interval parsing and cron conversion."""

from __future__ import annotations

from dataclasses import dataclass
import math
import re
from typing import Any

DEFAULT_INTERVAL = "10m"
DEFAULT_MAX_AGE_DAYS = 7

USAGE_MESSAGE = f"""Usage: /loop [interval] <prompt>

Run a prompt or slash command on a recurring interval.

Intervals: Ns, Nm, Nh, Nd (e.g. 5m, 30m, 2h, 1d). Minimum granularity is 1 minute.
If no interval is specified, defaults to {DEFAULT_INTERVAL}.

Examples:
  /loop 5m /babysit-prs
  /loop 30m check the deploy
  /loop 1h /standup 1
  /loop check the deploy          (defaults to {DEFAULT_INTERVAL})
  /loop check the deploy every 20m
  /loop list                      (list active recurring loops)
  /loop stop <id>                 (cancel a scheduled loop)"""

_LEADING_INTERVAL_RE = re.compile(r"^(\d+[smhd])(?:\s+(.*))?$", re.IGNORECASE | re.DOTALL)
_TRAILING_EVERY_RE = re.compile(
    r"^(.*?)\s+every\s+(\d+)\s*(s|sec|secs|second|seconds|m|min|mins|minute|minutes|h|hr|hrs|hour|hours|d|day|days)\s*$",
    re.IGNORECASE | re.DOTALL,
)
_UNIT_NORM: dict[str, str] = {
    "s": "s",
    "sec": "s",
    "secs": "s",
    "second": "s",
    "seconds": "s",
    "m": "m",
    "min": "m",
    "mins": "m",
    "minute": "m",
    "minutes": "m",
    "h": "h",
    "hr": "h",
    "hrs": "h",
    "hour": "h",
    "hours": "h",
    "d": "d",
    "day": "d",
    "days": "d",
}
_MINUTE_DIVISORS = (1, 2, 3, 4, 5, 6, 10, 12, 15, 20, 30)
_HOUR_DIVISORS = (1, 2, 3, 4, 6, 8, 12, 24)


@dataclass(frozen=True, slots=True)
class ParsedLoop:
    interval: str
    prompt: str
    rule: str  # "leading" | "trailing_every" | "default"


@dataclass(frozen=True, slots=True)
class CronConversion:
    cron: str
    human: str
    requested_interval: str
    effective_interval: str
    rounded_note: str = ""


def parse_loop_args(raw: str) -> ParsedLoop | None:
    """Parse `[interval] <prompt>` using exact 3-rule priority order. Returns `None` if prompt is empty."""
    text = (raw or "").strip()
    if not text:
        return None

    # Rule 1: Leading token matching ^\d+[smhd]$
    m1 = _LEADING_INTERVAL_RE.match(text)
    if m1:
        interval = m1.group(1).lower()
        prompt = (m1.group(2) or "").strip()
        if not prompt:
            return None
        return ParsedLoop(interval=interval, prompt=prompt, rule="leading")

    # Rule 2: Trailing "every <N><unit>" or "every <N> <unit-word>"
    m2 = _TRAILING_EVERY_RE.match(text)
    if m2:
        prompt = (m2.group(1) or "").strip()
        num = m2.group(2)
        unit = _UNIT_NORM[m2.group(3).lower()]
        if not prompt:
            return None
        return ParsedLoop(interval=f"{num}{unit}", prompt=prompt, rule="trailing_every")

    # Rule 3: Default interval (10m)
    return ParsedLoop(interval=DEFAULT_INTERVAL, prompt=text, rule="default")


def _nearest(val: int, choices: tuple[int, ...]) -> int:
    return min(choices, key=lambda c: (abs(c - val), c))


def interval_to_cron(interval: str) -> CronConversion:
    """Convert `Ns`/`Nm`/`Nh`/`Nd` into a clean 5-field cron expression with rounding notice when needed."""
    m = re.match(r"^(\d+)([smhd])$", (interval or "").strip().lower())
    if not m:
        raise ValueError(f"Unsupported interval: {interval!r} (expected Ns, Nm, Nh, or Nd)")
    raw_n = max(1, int(m.group(1)))
    unit = m.group(2)
    req = f"{raw_n}{unit}"

    if unit == "s":
        mins = max(1, math.ceil(raw_n / 60))
        note = f"Rounded `{req}` up to `{mins}m` (minimum cron granularity is 1 minute)."
        conv = interval_to_cron(f"{mins}m")
        return CronConversion(
            cron=conv.cron,
            human=conv.human,
            requested_interval=req,
            effective_interval=conv.effective_interval,
            rounded_note=note if not conv.rounded_note else f"{note} {conv.rounded_note}",
        )

    if unit == "m":
        if raw_n <= 59:
            if raw_n in _MINUTE_DIVISORS:
                human = "every minute" if raw_n == 1 else f"every {raw_n} minutes"
                return CronConversion(cron=f"*/{raw_n} * * * *", human=human, requested_interval=req, effective_interval=req)
            clean = _nearest(raw_n, _MINUTE_DIVISORS)
            human = "every minute" if clean == 1 else f"every {clean} minutes"
            return CronConversion(
                cron=f"*/{clean} * * * *",
                human=human,
                requested_interval=req,
                effective_interval=f"{clean}m",
                rounded_note=f"Rounded `{req}` to `{clean}m` for even cron intervals.",
            )
        # N >= 60 minutes -> hours
        hours = max(1, round(raw_n / 60))
        conv = interval_to_cron(f"{hours}h")
        note = "" if (raw_n % 60 == 0 and hours in _HOUR_DIVISORS) else f"Rounded `{req}` to `{conv.effective_interval}` for even cron intervals."
        return CronConversion(
            cron=conv.cron,
            human=conv.human,
            requested_interval=req,
            effective_interval=conv.effective_interval,
            rounded_note=note,
        )

    if unit == "h":
        if raw_n <= 23:
            if raw_n in _HOUR_DIVISORS:
                human = "every hour" if raw_n == 1 else f"every {raw_n} hours"
                return CronConversion(cron=f"0 */{raw_n} * * *", human=human, requested_interval=req, effective_interval=req)
            clean = _nearest(raw_n, _HOUR_DIVISORS)
            if clean == 24:
                return CronConversion(
                    cron="0 0 */1 * *",
                    human="every day at midnight",
                    requested_interval=req,
                    effective_interval="1d",
                    rounded_note=f"Rounded `{req}` to `1d` for even cron intervals.",
                )
            human = "every hour" if clean == 1 else f"every {clean} hours"
            return CronConversion(
                cron=f"0 */{clean} * * *",
                human=human,
                requested_interval=req,
                effective_interval=f"{clean}h",
                rounded_note=f"Rounded `{req}` to `{clean}h` for even cron intervals.",
            )
        days = max(1, round(raw_n / 24))
        conv = interval_to_cron(f"{days}d")
        note = "" if raw_n % 24 == 0 else f"Rounded `{req}` to `{days}d` for even cron intervals."
        return CronConversion(
            cron=conv.cron,
            human=conv.human,
            requested_interval=req,
            effective_interval=conv.effective_interval,
            rounded_note=note,
        )

    # unit == "d"
    days = max(1, min(raw_n, 31))
    human = "every day at midnight" if days == 1 else f"every {days} days at midnight"
    return CronConversion(cron=f"0 0 */{days} * *", human=human, requested_interval=req, effective_interval=f"{days}d")


def build_loop_skill_prompt(args: str) -> str:
    """Build the `/loop` prompt template (used if invoked as a skill)."""
    trimmed = (args or "").strip()
    if not trimmed:
        return USAGE_MESSAGE
    return (
        "# /loop — schedule a recurring prompt\n\n"
        "Parse the input below into `[interval] <prompt>` and schedule it with `cron_create` (`recurring: true`).\n"
        f"Default interval is `{DEFAULT_INTERVAL}`. Confirm the job ID, cron expression, cadence, and {DEFAULT_MAX_AGE_DAYS}-day auto-expiry "
        "(cancelable via `cron_delete`), then immediately execute the parsed prompt now.\n\n"
        f"## Input\n\n{trimmed}"
    )


async def execute_loop_command(
    arg: str,
    *,
    runtime: Any,
    session_id: str,
    agent: Any = None,
) -> dict[str, Any]:
    """Execute `/loop [interval] <prompt>`, `/loop list`, or `/loop stop <id>`."""
    raw = (arg or "").strip()
    if not raw or raw.lower() in ("help", "-h", "--help"):
        return {"ok": True, "command": "/loop", "output": USAGE_MESSAGE}

    low = raw.lower()
    if low == "list":
        jobs = [a for a in runtime.automations.list() if getattr(a, "status", "active") == "active"]
        if not jobs:
            return {"ok": True, "command": "/loop", "output": "No active recurring loops."}
        lines = [
            f"- `{j.id}` ({j.trigger.get('expr') or j.trigger.get('interval') or j.trigger.get('type')}) — {j.name}"
            for j in jobs
        ]
        return {"ok": True, "command": "/loop", "output": "Active loops:\n" + "\n".join(lines)}

    if low.startswith("stop ") or low.startswith("cancel ") or low.startswith("delete "):
        target_id = raw.split(None, 1)[1].strip()
        ok = runtime.automations.delete(target_id)
        if not ok:
            return {"ok": False, "command": "/loop", "error": f"No loop found with id `{target_id}`."}
        return {"ok": True, "command": "/loop", "deleted_id": target_id, "output": f"Stopped and deleted loop `{target_id}`."}

    parsed = parse_loop_args(raw)
    if parsed is None:
        return {"ok": True, "command": "/loop", "output": USAGE_MESSAGE}

    conv = interval_to_cron(parsed.interval)
    rec = runtime.automations.create(
        name=f"loop: {parsed.prompt[:40]}",
        trigger={"type": "cron", "expr": conv.cron},
        action={"type": "prompt", "prompt": parsed.prompt},
        session_id=session_id,
    )
    await runtime.automations.start(runtime, agent=agent)

    lines = [
        f"Scheduled recurring loop `{rec.id}`: `{parsed.prompt}`",
        f"- Cadence: **{conv.human}** (`{conv.cron}`)",
    ]
    if conv.rounded_note:
        lines.append(f"- Note: {conv.rounded_note}")
    lines.append(
        f"- Auto-expires after {DEFAULT_MAX_AGE_DAYS} days. Cancel anytime with `/loop stop {rec.id}` or `cron_delete`."
    )
    lines.append("Running the first iteration now...")

    return {
        "ok": True,
        "command": "/loop",
        "job_id": rec.id,
        "cron": conv.cron,
        "interval": conv.effective_interval,
        "prompt": parsed.prompt,
        "output": "\n".join(lines),
        "run_prompt": parsed.prompt,
    }
