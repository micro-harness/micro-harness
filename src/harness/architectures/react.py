# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/architectures/react.py - Default ReAct (Reason → Act → Observe) architecture with live streaming & recall.

"""Default ReAct (Reason → Act → Observe) architecture with live streaming & recall."""

from __future__ import annotations

import asyncio
import json
import time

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
    """Token-budget-triggered tool-result pruner.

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

        # Explicit/curated memory recall:
        # Injects curated MEMORY.md notes only (never raw cross-session transcripts).
        recalled_text = str(ctx.variables.get("_auto_memory") or "")
        if len(ctx.messages) <= 1:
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

            # Per-step dynamic resolution:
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

            # 4) Mid-turn user steering messages queued for this session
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

            ctx_win = int(getattr(getattr(ctx.model, "capabilities", None), "context_window", 128_000) or 128_000)
            model_msgs = _micro_compact_messages(
                model_msgs,
                keep_recent=12,
                token_threshold=max(64_000, int(ctx_win * 0.75)),
            )

            # Surface real remaining step/time budget without prescriptive rituals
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
                                f"[Resource Signal] Step {ctx.steps}/{ctx.budget.max_steps} "
                                f"(elapsed {ctx.elapsed:.0f}s). Conclude with your verified findings or next steps."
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
                    ctx.variables["_ws_instructions"] = ws_inj["framed_text"]
            ws_framed = ctx.variables.get("_ws_instructions")
            if ws_framed:
                model_msgs.insert(
                    1 if model_msgs and model_msgs[0].role == Role.SYSTEM else 0,
                    Message(role=Role.USER, content=str(ws_framed)),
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

            from ..core.compaction import (
                auto_compact_with_model,
                calculate_token_warning_state,
                get_effective_context_window_size,
            )

            eff_win = get_effective_context_window_size(ctx_win)
            est_tok = sum(estimate_tokens(m.content) for m in model_msgs)
            if (
                calculate_token_warning_state(est_tok, eff_win)["is_above_auto_compact_threshold"]
                and not ctx.variables.get("_auto_compacted_step")
                and len(model_msgs) > 8
            ):
                ctx.variables["_auto_compacted_step"] = ctx.steps
                before_len = len(model_msgs)
                model_msgs = await auto_compact_with_model(ctx.model, model_msgs, keep_recent=6)
                if len(model_msgs) < before_len:
                    await ctx.emit(
                        "context.compacted",
                        {"step": ctx.steps, "before": before_len, "after": len(model_msgs)},
                        durable=True,
                    )

            text_parts: list[str] = []
            think_parts: list[str] = []
            tool_calls: list[ToolCall] = []
            pre_exec_tasks: dict[str, asyncio.Task[ToolResult]] = {}
            step_usage = Usage()

            interrupted_by_steer = False
            finish_reason = ""
            max_retries = 2
            step_llm_start = 0.0
            step_first_token_at = 0.0
            step_llm_end = 0.0
            for attempt in range(max_retries + 1):
                try:
                    import inspect
                    stream_params = inspect.signature(ctx.model.stream).parameters
                    stream_kwargs: dict[str, Any] = {"tools": schemas or None}
                    if "reasoning_effort" in stream_params:
                        stream_kwargs["reasoning_effort"] = str(ctx.variables.get("_thinking_depth") or "medium")
                    if "max_tokens" in stream_params:
                        stream_kwargs["max_tokens"] = 32000
                    step_llm_start = time.perf_counter()
                    step_first_token_at = 0.0
                    step_llm_end = 0.0
                    stream_iter = ctx.model.stream(model_msgs, **stream_kwargs).__aiter__()
                    try:
                        while True:
                            if ctx.cancelled:
                                break
                            if ctx.steer_event.is_set():
                                interrupted_by_steer = True
                                break
                            next_task = asyncio.create_task(stream_iter.__anext__())
                            steer_wait = asyncio.create_task(ctx.steer_event.wait())
                            cancel_wait = asyncio.create_task(ctx.cancel_event.wait())
                            done, pending = await asyncio.wait(
                                {next_task, steer_wait, cancel_wait},
                                return_when=asyncio.FIRST_COMPLETED,
                            )
                            for p_task in pending:
                                p_task.cancel()
                            if steer_wait in done and next_task not in done:
                                interrupted_by_steer = True
                                try:
                                    await next_task
                                except (asyncio.CancelledError, StopAsyncIteration, Exception):
                                    pass
                                break
                            if cancel_wait in done and next_task not in done:
                                try:
                                    await next_task
                                except (asyncio.CancelledError, StopAsyncIteration, Exception):
                                    pass
                                break
                            try:
                                chunk = next_task.result()
                            except StopAsyncIteration:
                                break
                            if ctx.cancelled:
                                break
                            if ctx.steer_event.is_set():
                                interrupted_by_steer = True
                                break
                            if chunk.thinking:
                                if not step_first_token_at:
                                    step_first_token_at = time.perf_counter()
                                think_parts.append(chunk.thinking)
                                await ctx.emit("thinking.delta", {"step": ctx.steps, "delta": chunk.thinking})
                            if chunk.delta:
                                if not step_first_token_at:
                                    step_first_token_at = time.perf_counter()
                                text_parts.append(chunk.delta)
                                await ctx.emit("token.delta", {"step": ctx.steps, "delta": chunk.delta})
                            if chunk.tool_calls:
                                if not step_first_token_at:
                                    step_first_token_at = time.perf_counter()
                                tool_calls.extend(chunk.tool_calls)
                                # Streaming tool pre-execution: overlap concurrency-safe read-only tools with LLM streaming
                                for _tc in chunk.tool_calls:
                                    if (
                                        _tc.id not in pre_exec_tasks
                                        and _tc.name not in ("web_fetch", "web_search")
                                        and ctx.tools.is_concurrency_safe(_tc.name)
                                    ):
                                        pre_exec_tasks[_tc.id] = asyncio.create_task(
                                            ctx.tools.execute(
                                                _tc,
                                                plugins=ctx.plugins,
                                                spill=ctx.spill,
                                                permission_policy=ctx.permission_policy,
                                            )
                                        )
                            if chunk.usage is not None:
                                step_usage.add(chunk.usage)
                            if getattr(chunk, "finish_reason", ""):
                                finish_reason = str(chunk.finish_reason)
                    finally:
                        step_llm_end = time.perf_counter()
                        aclose = getattr(stream_iter, "aclose", None)
                        if aclose is not None:
                            try:
                                await aclose()
                            except Exception:
                                pass
                    break
                except Exception as exc:
                    err_l = str(exc).lower()
                    is_overflow = ("context" in err_l or "token" in err_l) and ("limit" in err_l or "length" in err_l or "400" in err_l or "too long" in err_l)
                    is_transient = any(tok in err_l for tok in ("429", "502", "503", "504", "timeout", "temporarily", "rate limit"))
                    has_images = any(getattr(m, "images", None) for m in model_msgs)
                    has_videos = any(getattr(m, "videos", None) for m in model_msgs)
                    is_media_err = is_transient or any(tok in err_l for tok in ("safety", "image", "vision", "video", "multimodal", "400", "500"))
                    if has_images and is_media_err and not text_parts and not ctx.variables.get("_mirage_fallback_applied"):
                        from ..perception.mirage import MiragePipeline, offload_oldest_images

                        mirage_pipe = ctx.variables.get("_mirage_pipeline")
                        if mirage_pipe is None:
                            mirage_pipe = MiragePipeline()
                            ctx.variables["_mirage_pipeline"] = mirage_pipe
                        offloaded = await offload_oldest_images(model_msgs, mirage_pipe, keep_latest=0)
                        if offloaded > 0:
                            ctx.variables["_mirage_fallback_applied"] = True
                            await ctx.emit(
                                "context.injection",
                                {
                                    "source": "mirage-fallback",
                                    "step": ctx.steps,
                                    "sections": [
                                        {
                                            "name": "mirage-fallback",
                                            "text": f"Direct image request failed ({exc}); converted {offloaded} image(s) via Mirage fallback.",
                                        }
                                    ],
                                },
                                durable=True,
                            )
                            continue
                    if has_videos and is_media_err and not text_parts and not ctx.variables.get("_video_fallback_applied"):
                        for m in model_msgs:
                            if getattr(m, "videos", None):
                                m.videos = []
                        ctx.variables["_video_fallback_applied"] = True
                        model_msgs.append(
                            Message(
                                role=Role.USER,
                                content=(
                                    f"<system-reminder>\nDirect video upload failed ({exc}). "
                                    "Inspect extracted frames or contact sheets as images instead.\n</system-reminder>"
                                ),
                            )
                        )
                        continue
                    if is_overflow and not text_parts and int(ctx.variables.get("_overflow_retries", 0)) < 2:
                        retries = int(ctx.variables.get("_overflow_retries", 0)) + 1
                        ctx.variables["_overflow_retries"] = retries
                        keep = 4 if retries == 1 else 1
                        model_msgs = _micro_compact_messages(model_msgs, keep_recent=keep, min_chars=80, force=True)
                        continue
                    if is_transient and not text_parts and attempt < max_retries:
                        await asyncio.sleep(0.5 * (2**attempt))
                        continue
                    raise

            if step_usage.cost_usd == 0.0 and (step_usage.input_tokens or step_usage.output_tokens):
                from ..providers.cost import estimate_cost_usd

                step_usage.cost_usd = estimate_cost_usd(
                    ctx.active_model_spec,
                    step_usage.input_tokens,
                    step_usage.output_tokens,
                    step_usage.cached_tokens,
                )
            ctx.usage.add(step_usage)
            step_llm_ms = max(0.0, (step_llm_end - step_llm_start) * 1000.0) if step_llm_end > step_llm_start else 0.0
            step_ttft_ms = (
                max(0.0, (step_first_token_at - step_llm_start) * 1000.0)
                if step_first_token_at > step_llm_start
                else 0.0
            )
            step_decode_ms = (
                max(0.0, (step_llm_end - step_first_token_at) * 1000.0)
                if (step_first_token_at and step_llm_end > step_first_token_at)
                else 0.0
            )
            effective_decode_ms = (
                step_decode_ms if step_decode_ms >= 20.0 else (step_llm_ms if step_llm_ms >= 20.0 else 0.0)
            )
            step_tps = (
                (step_usage.output_tokens / (effective_decode_ms / 1000.0))
                if (effective_decode_ms > 0 and step_usage.output_tokens > 0)
                else 0.0
            )
            if step_ttft_ms > 0 and not ctx.variables.get("_ttft_ms"):
                ctx.variables["_ttft_ms"] = step_ttft_ms
            if effective_decode_ms > 0 and step_usage.output_tokens > 0:
                ctx.variables["_decode_ms"] = float(ctx.variables.get("_decode_ms") or 0.0) + effective_decode_ms
            if step_llm_ms > 0:
                ctx.variables["_llm_ms"] = float(ctx.variables.get("_llm_ms") or 0.0) + step_llm_ms
            step_perf = {
                "ttft_ms": round(step_ttft_ms, 1),
                "decode_ms": round(effective_decode_ms, 1),
                "llm_ms": round(step_llm_ms, 1),
                "tok_per_sec": round(step_tps, 1),
            }
            content = "".join(text_parts)
            if interrupted_by_steer:
                for _t in pre_exec_tasks.values():
                    _t.cancel()
                pre_exec_tasks.clear()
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
                await ctx.emit("step.end", {"step": ctx.steps, "usage": step_usage.to_dict(), "interrupted": True, **step_perf}, durable=True)
                continue
            last_output = content

            thinking_text = "".join(think_parts)
            msg_meta: dict[str, Any] = {}
            if tool_calls and thinking_text:
                msg_meta["reasoning_content"] = thinking_text
            assistant_msg = Message(role=Role.ASSISTANT, content=content, tool_calls=tool_calls, metadata=msg_meta)
            ctx.add_message(assistant_msg)
            if ctx.time_context is not None:
                ctx.time_context.note_message(ctx.session_id)
            if ctx.memory is not None:
                ctx.memory.append_session_message(assistant_msg)

            if thinking_text.strip():
                await ctx.emit("thinking.complete", {"step": ctx.steps, "text": thinking_text}, durable=True)
            await ctx.emit("step.end", {"step": ctx.steps, "usage": step_usage.to_dict(), **step_perf}, durable=True)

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
                    finish_reason in ("length", "max_tokens")
                    and content.strip()
                    and int(ctx.variables.get("_max_tok_cont", 0)) < 2
                    and ctx.steps < ctx.budget.max_steps
                ):
                    ctx.variables["_max_tok_cont"] = int(ctx.variables.get("_max_tok_cont", 0)) + 1
                    ctx.add_message(
                        Message(
                            role=Role.USER,
                            content="Output hit max_tokens and was cut off. Continue directly from where you stopped.",
                        )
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
                    finish_reason == "tool_calls"
                    and not tool_calls
                    and not content.strip()
                    and not ctx.variables.get("_empty_tc_retried")
                    and ctx.steps < ctx.budget.max_steps
                ):
                    ctx.variables["_empty_tc_retried"] = True
                    ctx.add_message(
                        Message(
                            role=Role.USER,
                            content=(
                                "<system-reminder>\n"
                                "Your previous tool call was dropped or malformed by the provider (`finish_reason=tool_calls` with no parsed tool calls). "
                                "Retry the tool call now; if you were writing a very large file in one call, keep the call smaller or split it.\n"
                                "</system-reminder>"
                            ),
                        )
                    )
                    continue
                if not content.strip() and not ctx.cancelled:
                    if finish_reason in ("length", "max_tokens"):
                        raise RuntimeError(
                            "Model reached max output tokens (32000) while thinking without producing a final response. "
                            "Lower thinking effort or shorten context and retry."
                        )
                    if not thinking_text.strip():
                        raise RuntimeError(
                            "Provider returned an empty response (0 output tokens). Check provider status or try another model."
                        )
                    raise RuntimeError(
                        f"Model finished thinking without producing a final response (finish_reason={finish_reason or 'unknown'})."
                    )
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
                if tc_item.id in pre_exec_tasks:
                    return await pre_exec_tasks.pop(tc_item.id)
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

            from ..tools.registry import partition_tool_calls

            results_by_id: dict[str, ToolResult] = {}
            tools_interrupted_by_steer = False

            async def _run_batch_interruptible(items: list[ToolCall], parallel: bool) -> None:
                nonlocal tools_interrupted_by_steer
                if ctx.steer_event.is_set():
                    tools_interrupted_by_steer = True
                    return
                if parallel and len(items) > 1:
                    tasks = {tc_item.id: asyncio.create_task(_run_tc(tc_item)) for tc_item in items}
                    steer_wait = asyncio.create_task(ctx.steer_event.wait())
                    cancel_wait = asyncio.create_task(ctx.cancel_event.wait())
                    pending_tool_tasks = set(tasks.values())
                    while pending_tool_tasks:
                        done, _ = await asyncio.wait(
                            pending_tool_tasks | {steer_wait, cancel_wait},
                            return_when=asyncio.FIRST_COMPLETED,
                        )
                        if steer_wait in done or cancel_wait in done:
                            if steer_wait in done:
                                tools_interrupted_by_steer = True
                            for t in pending_tool_tasks:
                                if not t.done():
                                    t.cancel()
                            try:
                                await asyncio.wait_for(
                                    asyncio.gather(*pending_tool_tasks, return_exceptions=True),
                                    timeout=1.5,
                                )
                            except asyncio.TimeoutError:
                                pass
                            break
                        pending_tool_tasks -= done
                    steer_wait.cancel()
                    cancel_wait.cancel()
                    for tc_item in items:
                        t = tasks[tc_item.id]
                        if t.done() and not t.cancelled():
                            try:
                                results_by_id[tc_item.id] = t.result()
                            except Exception as exc:
                                results_by_id[tc_item.id] = ToolResult(
                                    call_id=tc_item.id, name=tc_item.name, content="", ok=False, error=str(exc)
                                )
                else:
                    for tc_item in items:
                        if ctx.steer_event.is_set():
                            tools_interrupted_by_steer = True
                            break
                        if ctx.cancelled:
                            break
                        t = asyncio.create_task(_run_tc(tc_item))
                        steer_wait = asyncio.create_task(ctx.steer_event.wait())
                        cancel_wait = asyncio.create_task(ctx.cancel_event.wait())
                        done, pending = await asyncio.wait(
                            {t, steer_wait, cancel_wait},
                            return_when=asyncio.FIRST_COMPLETED,
                        )
                        for p in pending:
                            p.cancel()
                        if t in done and not t.cancelled():
                            results_by_id[tc_item.id] = t.result()
                        else:
                            if steer_wait in done:
                                tools_interrupted_by_steer = True
                            if not t.done():
                                t.cancel()
                            try:
                                await asyncio.wait_for(t, timeout=1.5)
                            except (asyncio.CancelledError, asyncio.TimeoutError, Exception):
                                pass
                            break

            for is_parallel, batch in partition_tool_calls(tool_calls, ctx.tools):
                if tools_interrupted_by_steer or ctx.cancelled:
                    break
                await _run_batch_interruptible(batch, is_parallel)

            if tools_interrupted_by_steer:
                ctx.steer_event.clear()
                for _t in pre_exec_tasks.values():
                    _t.cancel()
                if pre_exec_tasks:
                    try:
                        await asyncio.wait_for(
                            asyncio.gather(*pre_exec_tasks.values(), return_exceptions=True),
                            timeout=1.0,
                        )
                    except asyncio.TimeoutError:
                        pass
                pre_exec_tasks.clear()
                for tc_item in tool_calls:
                    if tc_item.id not in results_by_id:
                        results_by_id[tc_item.id] = ToolResult(
                            call_id=tc_item.id,
                            name=tc_item.name,
                            content="",
                            ok=False,
                            error="Interrupted by user force-steer.",
                        )
            elif ctx.cancelled:
                for _t in pre_exec_tasks.values():
                    _t.cancel()
                if pre_exec_tasks:
                    try:
                        await asyncio.wait_for(
                            asyncio.gather(*pre_exec_tasks.values(), return_exceptions=True),
                            timeout=1.0,
                        )
                    except asyncio.TimeoutError:
                        pass
                pre_exec_tasks.clear()
                for tc_item in tool_calls:
                    if tc_item.id not in results_by_id:
                        results_by_id[tc_item.id] = ToolResult(
                            call_id=tc_item.id,
                            name=tc_item.name,
                            content="",
                            ok=False,
                            error="Cancelled by user.",
                        )

            tc_by_id = {tc.id: tc for tc in tool_calls}
            results = [results_by_id[tc.id] for tc in tool_calls]
            user_declined = False
            for res in results:
                await ctx.emit("tool.result", {"step": ctx.steps, **res.to_dict()}, durable=True)
                if res.ok and res.name in ("write_file", "edit_file", "notebook_edit", "multi_edit", "FileWriteTool", "FileEditTool", "NotebookEditTool"):
                    src_tc = tc_by_id.get(res.call_id)
                    args = (src_tc.arguments if src_tc and isinstance(src_tc.arguments, dict) else {})
                    raw_p = str(args.get("path") or args.get("file_path") or args.get("notebook_path") or "").strip()
                    if raw_p:
                        await ctx.emit("file.changed", {"path": raw_p, "tool": res.name}, durable=False)
                err_l = str(res.error or "").lower()
                if not res.ok and any(p in err_l for p in ("user denied", "user rejected", "declined by user", "rejected by user")):
                    user_declined = True
                    tool_content = (
                        "The user doesn't want to proceed with this tool use. The tool use was rejected "
                        "(eg. if it was a file edit, the new_string was NOT written to the file). "
                        "STOP what you are doing and wait for the user to tell you how to proceed."
                    )
                else:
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

            pending_images = [img for res in results if res.ok and res.images for img in res.images]
            if pending_images:
                use_mirage = bool(ctx.variables.get("_use_mirage", False))
                mirage_pipe = ctx.variables.get("_mirage_pipeline")
                if not use_mirage or mirage_pipe is None:
                    ctx.add_message(Message(role=Role.USER, content="Attached image(s) from tool output:", images=pending_images))
                else:
                    import base64 as _b64
                    from ..perception.mirage import ImageInput

                    mirage_texts: list[str] = []
                    for data_url in pending_images:
                        if data_url.startswith("data:") and ";base64," in data_url:
                            hdr, b64_part = data_url.split(";base64,", 1)
                            mime = hdr[5:]
                            mres = await mirage_pipe.process(
                                ImageInput(data=_b64.b64decode(b64_part), mime_type=mime),
                                event_bus=ctx.event_bus,
                                run_id=ctx.run_id,
                                agent_id=ctx.agent_id,
                                session_id=ctx.session_id,
                            )
                            mirage_texts.append(mres.to_context_text())
                    if mirage_texts:
                        ctx.add_message(Message(role=Role.USER, content="\n\n".join(mirage_texts)))
            pending_videos = [vid for res in results if res.ok and res.videos for vid in res.videos]
            if pending_videos:
                if bool(ctx.variables.get("_supports_video", False)):
                    ctx.add_message(Message(role=Role.USER, content="Attached video(s) from tool output:", videos=pending_videos))
                else:
                    ctx.add_message(
                        Message(
                            role=Role.USER,
                            content=(
                                "<system-reminder>\n"
                                "Active model does not support direct video input. Extract frames/contact sheets "
                                "(e.g. via ffmpeg) and inspect them as images instead.\n"
                                "</system-reminder>"
                            ),
                        )
                    )
            if user_declined:
                return RunResult(
                    run_id=ctx.run_id,
                    agent_id=ctx.agent_id,
                    session_id=ctx.session_id,
                    status=RunStatus.COMPLETED,
                    output="Stopped: tool use was declined by user.",
                    steps=ctx.steps,
                    usage=ctx.usage,
                    messages=list(ctx.messages),
                )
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
