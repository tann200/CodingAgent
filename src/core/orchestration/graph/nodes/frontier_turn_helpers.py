"""Turn preparation, LLM invocation, and wave tool-dispatch helpers for frontier_loop_node."""

from __future__ import annotations

import asyncio
import functools
import logging
import os
import re
from typing import Any, Awaitable, Callable, Dict, cast

from src.core.inference.image_messages import with_pictures
from src.core.inference.model_output_caps import apply_tier_call_policy
from src.core.inference.stream_choice import call_with_stream, wants_stream
from src.core.orchestration.graph.completion_contract import _MODIFYING_TOOL_NAMES
from src.core.orchestration.graph.nodes.model_errors import failed_call
from src.core.orchestration.graph.nodes.frontier_dispatch import (
    append_tool_result_to_history,
    capture_workspace_file_state,
    compute_tool_call_signature,
    execute_raw_tool,
    is_tool_result_failure,
    normalize_tool_calls_with_ids,
    partition_tool_call_waves,
    record_bash_mutations,
)
from src.core.orchestration.graph.nodes.frontier_repeat_guard import (
    check_repeat_block,
    update_failed_signature,
)
from src.core.orchestration.graph.nodes.frontier_messages import (
    _extract_content_text,
    _normalize_messages_for_native_tools,
    apply_thinking_suppression,
)
from src.core.orchestration.graph.nodes.frontier_toolcalls import _render_tool_calls_text, filter_truncated_tool_calls
from src.core.orchestration.graph.nodes.in_loop_verification import (
    build_inline_verification_message,
    capture_lint_baseline,
    run_inline_check,
    update_verified_file_hashes,
)
from src.core.orchestration.graph.nodes.repo_context import refresh_index_after_write
from src.core.orchestration.graph.nodes.tool_output_truncation import prune_tool_outputs
from src.core.orchestration.graph.nodes.tool_result_safety import envelope_untrusted_reads
from src.core.orchestration.graph.runtime_policy import resolve_effective_tool_schemas
from src.core.orchestration.graph.token_usage import record_turn_token_usage
from src.core.orchestration.graph.state import StateLike
from src.core.orchestration.pipeline.injection_watch import note_injection_detection
from src.core.orchestration.tool_parser import parse_response_tool_call, parse_tool_block

logger = logging.getLogger(__name__)
async def prepare_turn_messages_impl(
    orchestrator: Any,
    task: str,
    history: list,
    model_tier: str,
    turns_taken: int,
    retrieved_snippets: list | None = None,
    role: str = "operational",
    runtime_policy: Any = None,
    thinking_mode: str | None = None,
    model_name: str | None = None,
    tools_schema: list | None = None,
    quality_phase: str | None = None,
) -> list:
    """Build the messages list for one LLM turn while preserving the KV-cache prefix."""
    try:
        from src.core.context.context_builder import ContextBuilder
        from src.core.context.prompt_ledger import shorten_old_outputs
        from src.core.context.quality_profiles import quality_profile_from_runtime_policy
        from src.core.context.tool_output_pruning import condense_stale_large_tool_outputs
        from src.core.inference.server_context import clearing_share, prompt_budget
        from src.core.orchestration.event_bus import run_with_correlation
        from src.core.orchestration.provider_capabilities import (
            resolve_provider_capabilities as _resolve_pc,
        )

        cb = ContextBuilder(working_dir=getattr(orchestrator, "working_dir", None))
        prompt_tier = str(runtime_policy.get("policy_tier") or model_tier).lower() if isinstance(runtime_policy, dict) else model_tier
        token_budget, most = prompt_budget(orchestrator, prompt_tier)
        history = shorten_old_outputs(orchestrator, history, token_budget=token_budget, most=most, step_at=clearing_share(orchestrator, prompt_tier), shorten=lambda msgs, keep: prune_tool_outputs(condense_stale_large_tool_outputs(msgs, token_budget=token_budget), protect_tokens=keep))
        if tools_schema is None:
            tools_schema = resolve_effective_tool_schemas(
                orchestrator, runtime_policy, active_role=role
            )
        provider_caps = _resolve_pc(orchestrator)
        quality_profile = quality_profile_from_runtime_policy(
            runtime_policy, orchestrator=orchestrator
        )

        loop = asyncio.get_running_loop()
        # Use keywords: build_prompt's second positional parameter is
        # ``active_skills`` (list[str]), not retrieved snippets (list[dict]).
        # Passing snippets there produced an unhashable static-prompt cache key
        # and silently fell back to a stub prompt with no tools or context.
        partial_fn = functools.partial(
            cb.build_prompt,
            role_name=role,
            active_skills=[],
            quality_phase=quality_phase,
            quality_profile=quality_profile,
            task_description=task,
            tools=tools_schema or [],
            conversation=history,
            max_tokens=token_budget,
            retrieved_snippets=retrieved_snippets or [],
            provider_capabilities=provider_caps,
            model_tier=prompt_tier,
            model_name=model_name, clear_at=clearing_share(orchestrator, prompt_tier),
        )
        built_messages = await run_with_correlation(loop, None, partial_fn)
        messages = list(built_messages) if isinstance(built_messages, list) else []
        if not messages:
            messages = [
                {
                    "role": "system",
                    "content": f"You are a capable coding assistant. Task: {task}",
                }
            ]

        if provider_caps.get("supports_native_tools") and tools_schema:
            messages = _normalize_messages_for_native_tools(messages)
        return apply_thinking_suppression(messages, thinking_mode, model_name)
    except Exception as exc:
        logger.warning("frontier_loop_node: context build failed: %s", exc, exc_info=True)
        return [
            {
                "role": "system",
                "content": f"You are a capable coding assistant. Task: {task}",
            }
        ]

async def call_llm_for_turn_impl(
    messages: list,
    provider_name: str | None,
    model_name: str | None,
    orchestrator: Any,
    turns_taken: int,
    *,
    call_model_fn: Callable[..., Awaitable[Any]],
    model_tier: str = "frontier",
    role: str = "operational",
    runtime_policy: Any = None,
    thinking_mode: str | None = None,
    tools_schema: list | None = None,
) -> tuple[Any, str, list]:
    """Call the LLM via *call_model_fn* and extract ``(response, content_text, tool_calls)``."""
    if tools_schema is None:
        tools_schema = resolve_effective_tool_schemas(
            orchestrator, runtime_policy, active_role=role
        )

    from src.core.inference.server_context import runs_here
    _llm_timeout: int | None = 500  # owner's value 2027-01-01; explicit, overrides the adapter default (TG-18)
    if (provider_name or "").lower() in ("", "llama_server", "mlx", "mlx_lm", "ollama", "strata", "basalt", "basalt_qwen_abliterated", "litellm") or runs_here(orchestrator):
        _llm_timeout = int(float(os.getenv("CODINGAGENT_LOCAL_TIMEOUT", "600")))
    try:
        from src.core.orchestration.project_settings import get_active_settings as _gas_fl

        _ps_fl = _gas_fl()
        if _ps_fl and _ps_fl.max_llm_wait_seconds is not None:
            _llm_timeout = None if _ps_fl.max_llm_wait_seconds <= 0 else _ps_fl.max_llm_wait_seconds
    except Exception:
        pass

    _call_kwargs: Dict[str, Any] = dict(
        messages=await with_pictures(messages, orchestrator, provider_name, model_name),
        provider=provider_name,
        model=model_name,
        tools=tools_schema or None,
        timeout=_llm_timeout,  # TG-18: per-attempt HTTP window = resolved budget
    )
    if wants_stream(orchestrator, provider_name, tools_schema):
        _call_kwargs["stream"] = True
    _session_id = getattr(orchestrator, "_current_task_id", None)
    if isinstance(_session_id, str) and _session_id:
        _call_kwargs["session_id"] = _session_id
    if thinking_mode == "off":
        _call_kwargs["disable_thinking"] = True
    _pol_tier = runtime_policy.get("policy_tier") if isinstance(runtime_policy, dict) else getattr(runtime_policy, "policy_tier", None) if runtime_policy else None
    apply_tier_call_policy(_call_kwargs, _pol_tier)  # FA26-3: tier marker + output cap; configured caps win; net-LOC-neutral per the 600 node ceiling
    _ver_retries = int(getattr(orchestrator, "_last_verification_retries", 0) or 0)
    _retry_idx = max(_ver_retries, int(getattr(orchestrator, "_incomplete_nudge_retries", 0) or 0))
    if _retry_idx > 0:
        from src.core.orchestration.loop_guards import compute_retry_temperature

        if _ver_retries > 0:
            _call_kwargs["verification_retries"] = _ver_retries
        _call_kwargs["temperature"] = compute_retry_temperature(0.2, _retry_idx)
    from src.core.orchestration.task_receipt import run_timed_model_call

    response = await run_timed_model_call(
        call_with_stream(call_model_fn, _call_kwargs, orchestrator),
        orchestrator=orchestrator,
        turn=turns_taken,
        timeout=_llm_timeout and _llm_timeout * 3 + 30,  # TG-18: turn net covers the adapter's 3-attempt retry chain + backoff headroom
    )

    record_turn_token_usage(orchestrator, response, model_name or provider_name)
    try:
        from src.core.orchestration.run_journal import record_model_call
        record_model_call(orchestrator, turn=turns_taken, response=response, model=model_name or provider_name)
    except Exception:
        pass
    failure = failed_call(response, isinstance(response, dict) and bool(response.get("streamed") or _call_kwargs.get("stream")))
    if failure:
        raise RuntimeError(failure)

    content_text = _extract_content_text(response)

    tool_calls: list[Any] = []
    reasoning_text: str | None = None
    if isinstance(response, dict):
        choices = response.get("choices", [])
        if choices and len(choices) > 0:
            choice = choices[0] if isinstance(choices[0], dict) else {}
            msg = choice.get("message", {}) if isinstance(choice, dict) else {}
            if isinstance(msg, dict):
                tool_calls = list(msg.get("tool_calls") or [])
                reasoning_text = msg.get("reasoning_content") or msg.get("thinking")
            if not tool_calls and isinstance(choice, dict):
                tool_calls = list(choice.get("tool_calls") or [])
            tool_calls = filter_truncated_tool_calls(tool_calls, choice.get("finish_reason"))
        if not tool_calls and response.get("tool_calls"):
            tool_calls = list(response.get("tool_calls") or [])
    else:
        tool_calls = list(getattr(response, "tool_calls", None) or [])

    # Text-based tool parser fallback + reasoning_content rescue (TASK-29)
    if not tool_calls and (content_text or reasoning_text):
        try:
            content_for_parse = re.sub(
                r"<\|channel\|>thought.*?<\|/channel\|>", "", content_text or "", flags=re.DOTALL
            ).strip()
            parsed = parse_response_tool_call(content_for_parse, reasoning_text)
            if parsed and isinstance(parsed, dict) and (parsed.get("name") or parsed.get("tool")):
                tool_calls = [parsed]
        except Exception as exc:
            logger.debug("frontier_loop_node: tool parse error: %s", exc)
            tool_calls = []

    # Synthesize JSON tool-call text into content ONLY when running without native tool schemas
    if not tools_schema and tool_calls and not parse_tool_block(content_text or ""):
        synthesized_tool_text = _render_tool_calls_text(tool_calls)
        if synthesized_tool_text:
            content_text = (
                f"{content_text.rstrip()}\n\n{synthesized_tool_text}"
                if content_text.strip()
                else synthesized_tool_text
            )

    return response, content_text, tool_calls

async def dispatch_tool_calls_impl(
    tool_calls: list,
    history: list,
    state: StateLike,
    orchestrator: Any,
    model_tier: str,
    bus: Any,
    turns_taken: int,
    tool_call_count: int,
    max_tool_calls: int,
    iv_baselines: dict,
    *,
    sanitize_fn: Callable[[dict], dict],
    truncate_fn: Callable[[dict], dict],
    execute_raw_tool_fn: Callable[..., Awaitable[Any]] = execute_raw_tool,
    refresh_index_fn: Callable[..., Any] = refresh_index_after_write,
    use_native_tools: bool = False,
    max_parallel_reads: int = 1,
    normalized_calls: list | None = None,
    last_failed_sig: list | None = None,
    last_tool_args_out: dict | None = None,
    verified_hashes: dict | None = None,
) -> tuple[list, int, Dict[str, Any] | None, str | None, list]:
    """Execute tool calls in ordered waves (parallel read-only waves + serial mutations)."""
    last_result: Dict[str, Any] | None = None
    last_tool: str | None = None
    inline_verifications: list = []
    history = list(history)
    workdir = str(state.get("working_dir") or "")

    norm_calls = (
        normalized_calls
        if normalized_calls is not None
        else normalize_tool_calls_with_ids(tool_calls, turns_taken)
    )
    waves = partition_tool_call_waves(norm_calls, orchestrator, max_parallel_reads=max_parallel_reads)

    cancel_event = state.get("cancel_event") or (
        getattr(orchestrator, "cancel_event", None) if orchestrator else None
    )

    def _is_dispatch_cancelled() -> bool:
        try:
            return bool(
                cancel_event is not None
                and hasattr(cancel_event, "is_set")
                and cancel_event.is_set() is True
            )
        except Exception:
            return False

    executed_call_ids: set[str] = set()
    skip_reason = "Tool call skipped (tool budget exhausted)."

    for is_parallel, wave_items in waves:
        if _is_dispatch_cancelled():
            skip_reason = "Tool call cancelled before execution."
            break
        remaining = max_tool_calls - tool_call_count
        if remaining <= 0:
            break
        active_items = wave_items[:remaining]

        if is_parallel and len(active_items) > 1:
            was_repeat_blocked = False
            raw_results = await asyncio.gather(
                *[
                    execute_raw_tool_fn(
                        orchestrator,
                        {"name": t_name, "arguments": t_args},
                        model_tier,
                        run_async=True,
                        log=logger,
                    )
                    for (_cid, t_name, t_args, _otc) in active_items
                ]
            )
            paired_outcomes: list[tuple[Any, Any, Any]] = [
                (item, raw_res, None) for item, raw_res in zip(active_items, raw_results, strict=False)
            ]
        else:
            item = active_items[0]
            call_id, tool_name, tool_args, _ = item
            sig = compute_tool_call_signature(tool_name, tool_args)
            blocked_res = check_repeat_block(last_failed_sig, sig, tool_name)
            was_repeat_blocked = blocked_res is not None
            if blocked_res is not None:
                raw_res, iv_baseline = blocked_res, None
            else:
                if (
                    orchestrator
                    and hasattr(orchestrator, "begin_step_transaction")
                    and tool_name in _MODIFYING_TOOL_NAMES
                    and not getattr(orchestrator, "_step_snapshot_id", None)
                ):
                    try:
                        orchestrator.begin_step_transaction()
                    except Exception as _step_exc:
                        logger.debug("frontier_loop_node: begin_step_transaction skipped: %s", _step_exc)

                iv_baseline = capture_lint_baseline(tool_name, tool_args, workdir, iv_baselines)
                bash_before = await asyncio.to_thread(capture_workspace_file_state, workdir) if tool_name == "bash" and workdir else {}
                raw_res = await execute_raw_tool_fn(
                    orchestrator,
                    {"name": tool_name, "arguments": tool_args},
                    model_tier,
                    run_async=False,
                    log=logger,
                )
                if tool_name == "bash":
                    await asyncio.to_thread(record_bash_mutations, orchestrator, workdir, bash_before, str(tool_args.get("command") or ""))
            paired_outcomes = [(item, raw_res, iv_baseline)]

        for (call_id, tool_name, tool_args, _), raw_res, iv_baseline in paired_outcomes:
            executed_call_ids.add(str(call_id))
            if not isinstance(raw_res, dict):
                raw_res = {} if raw_res is None else {"ok": False, "error": str(raw_res)}
            tool_result = cast(Dict[str, Any], raw_res)
            tool_result = sanitize_fn(tool_result)
            note_injection_detection(orchestrator, tool_name, tool_result)
            tool_result = envelope_untrusted_reads(tool_name, tool_result)

            tool_call_count += 1
            last_result = tool_result
            last_tool = tool_name
            if isinstance(last_tool_args_out, dict):
                last_tool_args_out.clear()
                last_tool_args_out.update(tool_args)

            update_failed_signature(
                last_failed_sig,
                was_repeat_blocked,
                is_tool_result_failure(tool_result),
                compute_tool_call_signature(tool_name, tool_args),
                tool_result,
            )

            try:
                if bus:
                    from src.core.messaging.event_types import ToolResult

                    bus.publish_typed(ToolResult(tool=tool_name, result=tool_result, turn=turns_taken))
            except Exception:
                pass

            refresh_index_fn(tool_name, tool_args, workdir)
            append_tool_result_to_history(
                history=history,
                use_native_tools=use_native_tools,
                call_id=call_id,
                tool_name=tool_name,
                tool_args=tool_args,
                tool_result=tool_result,
                state=state,
                tool_call_count=tool_call_count,
                truncate_fn=truncate_fn,
            )

            iv_record = run_inline_check(tool_name, tool_args, tool_result, workdir, iv_baseline, orchestrator=orchestrator)
            if iv_record is not None:
                inline_verifications.append(iv_record)
                if isinstance(verified_hashes, dict):
                    update_verified_file_hashes(tool_args, workdir, iv_record, verified_hashes)
                iv_message = build_inline_verification_message(iv_record)
                if iv_message:
                    history.append(iv_message)

        if tool_call_count >= max_tool_calls:
            break

    # REM-06: Guarantee every native tool_call_id already committed on the assistant
    # message receives a paired role="tool" stub if a wave was cancelled or truncated.
    if use_native_tools and norm_calls:
        import json as _json

        for cid, t_name, _t_args, _otc in norm_calls:
            if str(cid) not in executed_call_ids:
                history.append(
                    {
                        "role": "tool",
                        "tool_call_id": cid,
                        "name": t_name,
                        "content": _json.dumps({"ok": False, "error": skip_reason}),
                    }
                )

    return history, tool_call_count, last_result, last_tool, inline_verifications

def enrich_loop_task(state: StateLike, task: str, repo_context: str) -> str:
    """Attach analyst findings, repo context, and active plan steps to the loop task."""
    analyst_findings: str = (state.get("analyst_findings") or "").strip()
    if analyst_findings:
        task = f"{task}\n\n<analyst_findings>\n{analyst_findings}\n</analyst_findings>"
    if repo_context:
        task = f"{task}\n\n{repo_context}"
    current_plan = state.get("current_plan")
    if isinstance(current_plan, list) and current_plan:
        steps_str = "\n".join(
            f"{i + 1}. {'[x]' if s.get('completed') else '[ ]'} {s.get('description', '')}"
            for i, s in enumerate(current_plan)
        )
        task = f"{task}\n\nExecution Plan (split steps to execute):\n{steps_str}"
    return task

def drain_operator_injections(
    state: StateLike, orchestrator: Any, history: list
) -> list:
    """Drain any in-flight operator steering injections into *history*."""
    inj_source = state.get("_pending_injections_source") or getattr(
        orchestrator, "_injection_source", None
    )
    if inj_source is None or not hasattr(inj_source, "pop_pending_injections"):
        return history
    try:
        mid_run_injections = inj_source.pop_pending_injections()
        if not mid_run_injections:
            return history
        updated = list(history)
        for inj_text in mid_run_injections:
            if inj_text and isinstance(inj_text, str):
                logger.info(
                    "frontier_loop_node: drained operator mid-run steering injection: %s",
                    inj_text[:60],
                )
                updated.append(
                    {
                        "role": "user",
                        "content": f"<operator_steering>\n{inj_text}\n</operator_steering>",
                    }
                )
        return updated
    except Exception as inj_exc:
        logger.debug("frontier_loop_node: pop_pending_injections failed: %s", inj_exc)
        return history

def response_triggers_compaction(
    response: Any,
    content_text: str,
    tool_calls: list,
    runtime_policy: Any,
    kv_gov: Any,
    is_context_overflow_fn: Callable[[str], bool],
) -> bool:
    """Return True when LLM response signals context overflow or KV-governor compaction."""
    from src.core.inference.kv_cache_governor import CompactionAction

    if (isinstance(response, dict) and response.get("context_overflow") is True) or is_context_overflow_fn(
        content_text
    ):
        logger.warning("frontier_loop_node: context overflow in LLM response")
        return True

    if isinstance(response, dict):
        prompt_toks = int(response.get("prompt_tokens") or 0)
        is_clean_final = (not tool_calls) and bool((content_text or "").strip())
        if isinstance(runtime_policy, dict) and prompt_toks > 0:
            ctx_win = int(runtime_policy.get("context_window") or 0)
            trig_ratio = float(runtime_policy.get("compaction_trigger_ratio") or 0.80)
            if ctx_win >= 1024 and prompt_toks >= int(ctx_win * trig_ratio) and not is_clean_final:
                return True

        if kv_gov is not None:
            resp_total = int(response.get("total_tokens") or 0)
            if resp_total <= 0:
                resp_total = prompt_toks + int(response.get("completion_tokens") or 0)
            if resp_total > 0:
                kv_state = kv_gov.on_context_update(resp_total)
                if kv_state.action in (CompactionAction.COMPACT, CompactionAction.FORCE_COMPACT) and not is_clean_final:
                    return True
    return False

def resolve_provider_and_governor(
    orchestrator: Any, state: StateLike
) -> tuple[str | None, str | None, bool, Any]:
    """Resolve provider capabilities and an optional KV-cache governor."""
    from src.core.inference.kv_cache_governor import get_or_create_governor_for_orchestrator

    provider_name: str | None = None
    model_name: str | None = None
    supports_native: bool = True
    try:
        from src.core.inference.provider_utils import resolve_provider_capabilities

        caps = resolve_provider_capabilities(
            orchestrator, getattr(orchestrator, "adapter", None) if orchestrator else None
        )
        provider_name = caps.get("provider_name") or None
        model_name = caps.get("model") or None
        supports_native = bool(caps.get("supports_native_tools", True))
    except Exception:
        provider_name = None
        model_name = None

    kv_gov: Any = None
    try:
        if model_name:
            kv_gov = get_or_create_governor_for_orchestrator(
                orchestrator, model_name, state=dict(state)
            )
    except Exception:
        pass
    return provider_name, model_name, supports_native, kv_gov

def resume_pending_action(
    pending_action: Dict[str, Any],
    history: list,
    turns_taken: int,
    use_native_tools: bool,
) -> tuple[list, list, list]:
    """Resume an approved ``pending_action`` (single or multi-tool batch) into ``(tool_calls, normalized_calls, history)``."""
    from src.core.orchestration.graph.nodes.frontier_dispatch import (
        build_native_assistant_message,
        normalize_tool_calls_with_ids,
    )
    from src.core.orchestration.graph.nodes.frontier_toolcalls import (
        _append_tool_call_history,
    )

    batch = pending_action.get("pending_tool_calls")
    if isinstance(batch, list) and batch:
        tool_calls = list(batch)
    else:
        tool_calls = [pending_action]
    assistant_content = str(pending_action.get("assistant_content") or "")
    normalized_calls = normalize_tool_calls_with_ids(tool_calls, turns_taken)
    if use_native_tools:
        if history and history[-1].get("role") == "assistant" and history[-1].get("tool_calls"):
            existing_tcs = history[-1]["tool_calls"]
            reconciled = []
            for idx, (cid, tn, ta, otc) in enumerate(normalized_calls):
                if idx < len(existing_tcs) and isinstance(existing_tcs[idx], dict) and existing_tcs[idx].get("id"):
                    ecid = str(existing_tcs[idx]["id"])
                    reconciled.append((ecid, tn, ta, {**otc, "id": ecid}))
                else:
                    reconciled.append((cid, tn, ta, otc))
            normalized_calls = reconciled
        else:
            history = list(history)
            history.append(
                build_native_assistant_message(
                    assistant_content, [item[3] for item in normalized_calls]
                )
            )
    else:
        history = _append_tool_call_history(history, tool_calls)
    return tool_calls, normalized_calls, history
