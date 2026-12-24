# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/architectures/react.py - Default ReAct (Reason → Act → Observe) architecture with live streaming & recall.

"""Default ReAct (Reason → Act → Observe) architecture with live streaming & recall."""

from __future__ import annotations

import asyncio
import json

from ..core.context import ExecutionContext, estimate_tokens
from ..core.types import Message, Role, RunResult, RunStatus, ToolCall, ToolResult, Usage
from .base import Architecture


_COMPACTABLE_TOOLS = frozenset(
    {"read_file", "read_files", "run_shell", "grep_text", "glob_files", "web_fetch", "run_python_batch"}
)


def _micro_compact_messages(
    msgs: list[Message],
    *,
    keep_recent: int = 6,
    min_chars: int = 240,
    token_threshold: int = 0,
    force: bool = False,
) -> list[Message]:
    """Token-budget-triggered tool-result pruner (`evan` `compaction-tool-result-pruner` pattern).

    Keeps the SYSTEM + tool-schema prefix byte-identical for KV-cache hits and only
    prunes older `Role.TOOL` payloads when working tokens exceed `token_threshold`
    (or when `force=True` on context overflow).
    """
    if not force and token_threshold > 0:
        total_tok = sum(estimate_tokens(m.content) for m in msgs)
        if total_tok <= token_threshold:
            return msgs
    tool_indices = [i for i, m in enumerate(msgs) if m.role == Role.TOOL]
    if len(tool_indices) <= keep_recent:
        return msgs
    cutoff = set(tool_indices[:-keep_recent])
    out: list[Message] = []
    for i, m in enumerate(msgs):
        if i in cutoff and (m.name or "") in _COMPACTABLE_TOOLS and len(m.content) > min_chars:
            out.append(
                Message(
                    role=m.role,
                    content=f"[Old {m.name or 'tool'} result cleared ({len(m.content)} chars)]",
                    tool_call_id=m.tool_call_id,
                    name=m.name,
                    created_at=m.created_at,
                )
            )
        else:
            out.append(m)
    return out


class ReActArchitecture(Architecture):
    """Minimal, budget-guarded ReAct loop emitting durable + transient stream events."""

    name = "react"

    def __init__(self, *, recall_token_budget: int = 800) -> None:
        self.recall_token_budget = recall_token_budget

    async def execute(self, ctx: ExecutionContext) -> RunResult:
        last_output = ""

        # Explicit/curated memory recall (`evan` `auto-memory` pattern):
        # Injects curated MEMORY.md notes only (never raw cross-session transcripts).
        recalled_text = str(ctx.variables.get("_auto_memory") or "")
        rc_sections = ctx.build_runtime_context_sections(recalled_text)
        if rc_sections:
            await ctx.emit(
                "context.injection",
                {
                    "source": "runtime-context",
                    "form": "snapshot",
                    "supersedes_earlier": True,
                    "sections": [{"name": s["name"], "text": s["text"][:500]} for s in rc_sections],
                },
                durable=True,
            )

        while True:
            if ctx.cancelled:
                return RunResult(
                    run_id=ctx.run_id,
                    agent_id=ctx.agent_id,
                    session_id=ctx.session_id,
                    status=RunStatus.CANCELLED,
                    output=last_output,
                    steps=ctx.steps,
                    usage=ctx.usage,
                    error="cancelled",
                    messages=list(ctx.messages),
                )

            budget_err = ctx.check_budget()
            if budget_err is not None:
                fallback_out = last_output.strip() if last_output else ""
                if not fallback_out:
                    fallback_out = f"[Stopped: {budget_err} after {ctx.steps} step(s).]"
                return RunResult(
                    run_id=ctx.run_id,
                    agent_id=ctx.agent_id,
                    session_id=ctx.session_id,
                    status=RunStatus.FAILED,
                    output=fallback_out,
                    steps=ctx.steps,
                    usage=ctx.usage,
                    error=budget_err,
                    messages=list(ctx.messages),
                )

            ctx.steps += 1
            await ctx.emit("step.start", {"step": ctx.steps}, durable=True)

            # DeepSeek-Harness per-step dynamic resolution:
            # 1) Model switching mid-turn (emits durable `model.selection`)
            if ctx.model_resolver is not None:
                resolved = ctx.model_resolver()
                if resolved is not None:
                    new_spec, new_provider = resolved
                    if new_spec and new_spec != ctx.active_model_spec:
                        prev_spec = ctx.active_model_spec
                        ctx.model = new_provider
                        ctx.active_model_spec = new_spec
                        await ctx.emit(
                            "model.selection",
                            {"previous": prev_spec, "model": new_spec, "step": ctx.steps},
                            durable=True,
                        )

            # 2) Live tool registry refresh mid-turn (picks up hot-plugged tools/genui/extensions)
            schemas = ctx.tools.schemas() if ctx.tools is not None else []

            # 3) Mid-turn skill injections queued for this session
            if ctx.skill_queue_getter is not None:
                for sk in ctx.skill_queue_getter():
                    sk_name = str(sk.get("name") or "skill")
                    sk_content = str(sk.get("content") or "")
                    if not sk_content:
                        continue
                    framed = f'<skill_injection name="{sk_name}">\n{sk_content}\n</skill_injection>'
                    ctx.add_message(Message(role=Role.USER, content=framed))
                    if ctx.memory is not None:
                        ctx.memory.append_session_message(Message(role=Role.USER, content=framed))
                    await ctx.emit(
                        "context.injection",
                        {
                            "source": f"skill:{sk_name}",
                            "name": sk_name,
                            "step": ctx.steps,
                            "sections": [{"name": sk_name, "text": sk_content[:500]}],
                        },
                        durable=True,
                    )

            # 4) Mid-turn user steering messages queued for this session (deepseek-harness next-step inbox)
            if ctx.steer_queue_getter is not None:
                for steer_text in ctx.steer_queue_getter():
                    if not steer_text:
                        continue
                    steer_msg = Message(role=Role.USER, content=steer_text)
                    ctx.add_message(steer_msg)
                    if ctx.memory is not None:
                        ctx.memory.append_session_message(steer_msg)
                    await ctx.emit(
                        "run.steered",
                        {"step": ctx.steps, "message": steer_text},
                        durable=True,
                    )

            model_msgs = ctx.build_model_messages(recalled_text)
            pulse = ctx.variables.get("_repo_pulse") if ctx.steps == 1 else None
            if pulse:
                model_msgs.append(Message(role=Role.USER, content=str(pulse)))

            ctx_win = int(getattr(getattr(ctx.model, "capabilities", None), "context_window", 128_000) or 128_000)
            model_msgs = _micro_compact_messages(
                model_msgs,
                keep_recent=12,
                token_threshold=max(64_000, int(ctx_win * 0.75)),
            )

            # Soft wrap-up & pre-completion self-verification nudge before hitting step/wall limits
            if not ctx.variables.get("_wrapup_nudged"):
                near_steps = ctx.budget.max_steps > 4 and ctx.steps >= ctx.budget.max_steps - 2
                near_wall = (
                    ctx.budget.max_wall_seconds is not None
                    and ctx.budget.max_wall_seconds > 10
                    and ctx.elapsed >= ctx.budget.max_wall_seconds * 0.78
                )
                if near_steps or near_wall:
                    ctx.variables["_wrapup_nudged"] = True
                    model_msgs.append(
                        Message(
                            role=Role.USER,
                            content=(
                                "[Budget Notice] Approaching step/time limit. Ensure every requested output file exists "
                                "at the exact path, run a final verification command against the expected format/values, "
                                "and conclude promptly."
                            ),
                        )
                    )
            if ctx.agent_instructions is not None and ctx.workspace_root is not None:
                ws_inj = await ctx.agent_instructions.inject_and_emit(
                    event_bus=ctx.event_bus,
                    run_id=ctx.run_id,
                    agent_id=ctx.agent_id,
                    session_id=ctx.session_id,
                    workspace_root=ctx.workspace_root,
                )
                if ws_inj is not None:
                    model_msgs.insert(
                        1 if model_msgs and model_msgs[0].role == Role.SYSTEM else 0,
                        Message(role=Role.USER, content=ws_inj["framed_text"]),
                    )
            if ctx.time_context is not None:
                inj = await ctx.time_context.inject_and_emit(
                    event_bus=ctx.event_bus,
                    run_id=ctx.run_id,
                    agent_id=ctx.agent_id,
                    session_id=ctx.session_id,
                    step=ctx.steps,
                    client_time_zone=ctx.client_time_zone,
                )
                if inj is not None:
                    model_msgs.append(Message(role=Role.USER, content=inj["framed_text"]))

            model_msgs = await ctx.plugins.run_waterfall("agent/pre-step", model_msgs, lambda m: _identity(m))

            text_parts: list[str] = []
            tool_calls: list[ToolCall] = []
            step_usage = Usage()

            interrupted_by_steer = False
            try:
                async for chunk in ctx.model.stream(model_msgs, tools=schemas or None):
                    if ctx.cancelled:
                        break
                    if ctx.steer_event.is_set():
                        interrupted_by_steer = True
                        break
                    if chunk.thinking:
                        await ctx.emit("thinking.delta", {"step": ctx.steps, "delta": chunk.thinking})
                    if chunk.delta:
                        text_parts.append(chunk.delta)
                        await ctx.emit("token.delta", {"step": ctx.steps, "delta": chunk.delta})
                    if chunk.tool_calls:
                        tool_calls.extend(chunk.tool_calls)
                    if chunk.usage is not None:
                        step_usage.add(chunk.usage)
            except Exception as exc:
                err_l = str(exc).lower()
                is_overflow = ("context" in err_l or "token" in err_l) and ("limit" in err_l or "length" in err_l or "400" in err_l)
                if is_overflow and not ctx.variables.get("_overflow_retried") and not text_parts:
                    ctx.variables["_overflow_retried"] = True
                    trimmed = _micro_compact_messages(model_msgs, keep_recent=2, min_chars=80, force=True)
                    async for chunk in ctx.model.stream(trimmed, tools=schemas or None):
                        if ctx.cancelled:
                            break
                        if chunk.thinking:
                            await ctx.emit("thinking.delta", {"step": ctx.steps, "delta": chunk.thinking})
                        if chunk.delta:
                            text_parts.append(chunk.delta)
                            await ctx.emit("token.delta", {"step": ctx.steps, "delta": chunk.delta})
                        if chunk.tool_calls:
                            tool_calls.extend(chunk.tool_calls)
                        if chunk.usage is not None:
                            step_usage.add(chunk.usage)
                else:
                    raise

            ctx.usage.add(step_usage)
            content = "".join(text_parts)
            if interrupted_by_steer:
                ctx.steer_event.clear()
                tool_calls = []
                if content.strip():
                    content = content.rstrip() + "\n[interrupted by user steering]"
                last_output = content
                if content:
                    assistant_msg = Message(role=Role.ASSISTANT, content=content)
                    ctx.add_message(assistant_msg)
                    if ctx.memory is not None:
                        ctx.memory.append_session_message(assistant_msg)
                await ctx.emit("step.end", {"step": ctx.steps, "usage": step_usage.to_dict(), "interrupted": True}, durable=True)
                continue
            last_output = content

            assistant_msg = Message(role=Role.ASSISTANT, content=content, tool_calls=tool_calls)
            ctx.add_message(assistant_msg)
            if ctx.time_context is not None:
                ctx.time_context.note_message(ctx.session_id)
            if ctx.memory is not None:
                ctx.memory.append_session_message(assistant_msg)

            await ctx.emit("step.end", {"step": ctx.steps, "usage": step_usage.to_dict()}, durable=True)

            if not tool_calls:
                if ctx.steer_queue_getter is not None:
                    pending_steers = [s for s in ctx.steer_queue_getter() if s]
                    if pending_steers and ctx.steps < ctx.budget.max_steps:
                        for steer_text in pending_steers:
                            steer_msg = Message(role=Role.USER, content=steer_text)
                            ctx.add_message(steer_msg)
                            if ctx.memory is not None:
                                ctx.memory.append_session_message(steer_msg)
                            await ctx.emit(
                                "run.steered",
                                {"step": ctx.steps, "message": steer_text},
                                durable=True,
                            )
                        continue
                if (
                    not content.strip()
                    and ctx.steps > 1
                    and not ctx.variables.get("_empty_synth_nudged")
                    and ctx.steps < ctx.budget.max_steps
                ):
                    ctx.variables["_empty_synth_nudged"] = True
                    ctx.add_message(
                        Message(
                            role=Role.USER,
                            content=(
                                "[Synthesis Required] You completed tool calls without a final response. "
                                "Summarize your findings and verified results concisely for the user."
                            ),
                        )
                    )
                    continue
                if (
                    ctx.variables.get("_unverified_edits")
                    and not ctx.variables.get("_verify_nudged")
                    and ctx.steps < ctx.budget.max_steps
                ):
                    ctx.variables["_verify_nudged"] = True
                    nudge = Message(
                        role=Role.USER,
                        content=(
                            "[Verification Check] You modified workspace files without running a verification "
                            "command afterward. Run a quick test or syntax check on your output before concluding."
                        ),
                    )
                    ctx.add_message(nudge)
                    continue
                return RunResult(
                    run_id=ctx.run_id,
                    agent_id=ctx.agent_id,
                    session_id=ctx.session_id,
                    status=RunStatus.COMPLETED,
                    output=content,
                    steps=ctx.steps,
                    usage=ctx.usage,
                    messages=list(ctx.messages),
                )

            # Track dirty-file verification state across write/edit vs shell/verify calls
            for tc in tool_calls:
                if tc.name in ("write_file", "edit_file", "multi_edit"):
                    if str(tc.arguments.get("verify_cmd", "")).strip():
                        ctx.variables["_unverified_edits"] = False
                    else:
                        ctx.variables["_unverified_edits"] = True
                elif tc.name in ("run_shell", "run_python_batch"):
                    ctx.variables["_unverified_edits"] = False

            # Execute tool calls concurrently via asyncio.gather (with identical web loop guard)
            for tc in tool_calls:
                await ctx.emit("tool.call", {"step": ctx.steps, "call_id": tc.id, "name": tc.name, "args": tc.arguments}, durable=True)

            call_counts: dict[str, int] = ctx.variables.setdefault("_identical_call_counts", {})

            async def _run_tc(tc_item: ToolCall) -> ToolResult:
                if tc_item.name in ("web_fetch", "web_search"):
                    sig = f"{tc_item.name}:{json.dumps(tc_item.arguments, sort_keys=True, default=str)}"
                    cnt = call_counts.get(sig, 0) + 1
                    call_counts[sig] = cnt
                    if cnt > 2:
                        return ToolResult(
                            call_id=tc_item.id,
                            name=tc_item.name,
                            ok=False,
                            content="",
                            error=(
                                f"Duplicate {tc_item.name} blocked after {cnt - 1} identical calls in this run; "
                                "use earlier output or vary arguments."
                            ),
                        )
                return await ctx.tools.execute(
                    tc_item,
                    plugins=ctx.plugins,
                    spill=ctx.spill,
                    permission_policy=ctx.permission_policy,
                )

            results = await asyncio.gather(*(_run_tc(tc) for tc in tool_calls))
            for res in results:
                await ctx.emit("tool.result", {"step": ctx.steps, **res.to_dict()}, durable=True)
                tool_content = res.content if res.ok else f"ERROR: {res.error}"
                tool_msg = Message(
                    role=Role.TOOL,
                    content=tool_content,
                    tool_call_id=res.call_id,
                    name=res.name,
                )
                ctx.add_message(tool_msg)
                if ctx.memory is not None:
                    ctx.memory.append_session_message(tool_msg)
            if ctx.repeat_guard is not None:
                for tc in tool_calls:
                    rem = await ctx.repeat_guard.observe_and_emit(
                        event_bus=ctx.event_bus,
                        run_id=ctx.run_id,
                        agent_id=ctx.agent_id,
                        session_id=ctx.session_id,
                        call=tc,
                    )
                    if rem is not None:
                        ctx.add_message(Message(role=Role.USER, content=rem["framed_text"]))


async def _identity(value):
    return value
