"""Response-building helpers for the inference loop."""

from __future__ import annotations

import asyncio
import contextvars as _cv
import json
import re
import threading as _threading
from typing import Any, Dict

from src.core.logger import logger as guilogger
from src.core.inference.provider_utils import (
    resolve_provider_and_model as _resolve_provider_and_model,
)
from src.core.orchestration.tool_result_formatter import (
    format_tool_result as _format_tool_result,
)
from src.core.orchestration.work_summary import _generate_work_summary


def _build_assistant_message(
    assistant_msgs: list,
    tool_results: list,
    last_tool_name: str | None,
) -> str:
    """Build the assistant message from tool results or raw assistant text."""
    if not assistant_msgs:
        return ""

    last_assistant = assistant_msgs[-1]
    _last_stripped = re.sub(
        r"<think>.*?</think>", "", last_assistant, flags=re.DOTALL
    ).strip()

    _is_tool_call_msg = (
        not last_assistant
        or _last_stripped.startswith("name:")
        or _last_stripped.startswith("```yaml")
        or _last_stripped.startswith("```\nname:")
        or (_last_stripped.startswith("```") and "name:" in _last_stripped)
    )

    if tool_results and _is_tool_call_msg:
        assistant_message = ""
        for i, result in enumerate(tool_results):
            tool_name = None
            if i == len(tool_results) - 1 and last_tool_name:
                tool_name = last_tool_name
            formatted = _format_tool_result(result, tool_name)
            if formatted:
                if assistant_message and not assistant_message.endswith("\n"):
                    assistant_message += "\n"
                assistant_message += formatted + "\n"
        return assistant_message.strip()
    return last_assistant


def _sync_msg_mgr_with_final_history(orch: Any, final_state: Dict[str, Any]) -> None:
    """Sync graph-produced history (including compactions and tool call metadata) into MessageManager."""
    if not final_state or "history" not in final_state:
        return

    final_history = list(final_state["history"] or [])
    if not final_history:
        return

    lock = getattr(orch.msg_mgr, "_lock", None)

    def _apply() -> None:
        # Graph execution already managed compaction via compact_node; syncing
        # final_state back into MessageManager must never fire a post-commit LLM
        # compaction call via compact_callback (which wastes turns/quota and can
        # stall headless exits on 429 retries).
        orig_compact_cb = getattr(orch.msg_mgr, "compact_callback", None)
        has_compact_cb = hasattr(orch.msg_mgr, "compact_callback")
        if has_compact_cb:
            orch.msg_mgr.compact_callback = None
        try:
            msgs_before = list(orch.msg_mgr.messages)
            msg_count_before = len(msgs_before)

            # Detect compaction through the shared marker parser so every producer
            # (auto, LLM, graph, MessageManager, legacy snapshots) is recognized.
            try:
                from src.core.memory.compaction_marker import (
                    is_compaction_summary,
                    migrate_history,
                )

                normalized_history = migrate_history(final_history)
                is_compacted = len(normalized_history) <= msg_count_before and any(
                    is_compaction_summary(turn) for turn in normalized_history[:2]
                )
            except Exception:
                normalized_history = final_history
                is_compacted = len(final_history) < msg_count_before

            if is_compacted:
                if hasattr(orch.msg_mgr, "clear"):
                    orch.msg_mgr.clear()
                else:
                    orch.msg_mgr.messages.clear()
                for turn in normalized_history:
                    extras = {k: turn[k] for k in ("tool_calls", "tool_call_id", "name") if k in turn and turn[k] is not None}
                    orch.msg_mgr.append(turn.get("role", "user"), turn.get("content", ""), **extras)
                return

            if len(normalized_history) <= msg_count_before:
                return

            new_turns = normalized_history[msg_count_before:]
            for turn in new_turns:
                extras = {k: turn[k] for k in ("tool_calls", "tool_call_id", "name") if k in turn and turn[k] is not None}
                orch.msg_mgr.append(turn.get("role", "user"), turn.get("content", ""), **extras)
        finally:
            if has_compact_cb:
                orch.msg_mgr.compact_callback = orig_compact_cb

    if lock is not None:
        with lock:
            _apply()
    else:
        _apply()


def _extract_assistant_and_tool_results(
    final_state: Dict[str, Any],
) -> Dict[str, Any]:
    """Extract assistant messages and parsed tool results from final history."""
    assistant_msgs = [
        m["content"] for m in final_state.get("history", []) if m["role"] == "assistant"
    ]
    tool_results = []
    last_tool_name = None

    for i, m in enumerate(final_state.get("history", [])):
        is_tool_result = m.get("role") == "tool" or (
            m.get("role") == "user"
            and "tool_execution_result" in (m.get("content") or "")
        )
        if not is_tool_result:
            continue

        content = m.get("content", "")
        tool_name = None
        if i > 0:
            prev_msg = final_state["history"][i - 1]
            if prev_msg.get("role") == "assistant":
                try:
                    from src.core.orchestration.tool_parser import parse_tool_block

                    parsed = parse_tool_block(prev_msg.get("content", ""))
                    if parsed and parsed.get("name"):
                        tool_name = parsed["name"]
                except Exception:
                    pass

        if "tool_execution_result" in content:
            try:
                data = json.loads(content)
                if isinstance(data, dict) and "tool_execution_result" in data:
                    ter = data["tool_execution_result"]
                    if isinstance(ter, dict) and "result" in ter:
                        result = ter["result"]
                    elif isinstance(ter, dict):
                        result = ter
                    else:
                        result = ter
                    tool_results.append(result)
                    if tool_name:
                        last_tool_name = tool_name
                elif isinstance(data, dict) and "result" in data:
                    tool_results.append(data["result"])
                    if tool_name:
                        last_tool_name = tool_name
                elif isinstance(data, dict) and data.get("ok"):
                    tool_results.append(data)
                    if tool_name:
                        last_tool_name = tool_name
            except (json.JSONDecodeError, TypeError):
                tool_results.append(content)
        elif content:
            tool_results.append(content)

    return {
        "assistant_msgs": assistant_msgs,
        "tool_results": tool_results,
        "last_tool_name": last_tool_name,
    }


_SUCCESS_STATUSES = frozenset({"completed", "complete", "ok", "success", "done"})
_FAILURE_STATUSES = frozenset({"failed", "error", "errored"})
_CANCEL_STATUSES = frozenset({"cancelled", "canceled"})
_NON_TERMINAL_STATUSES = frozenset(
    {
        "running",
        "awaiting_approval",
        "verifying",
        "recovering",
        "pending",
        "in_progress",
        "blocked",
        "partial",
    }
)


def _safe_error_text(value: Any) -> str:
    """Return a redacted error string; never emit raw text if redaction fails."""
    try:
        from src.core.security.redaction import redact_secrets

        return redact_secrets(str(value))
    except Exception:
        return "[redaction unavailable]"


def _derive_run_status(final_state: Any) -> tuple[str, str | None, list[str], bool]:
    """Derive a fail-closed status/error pair from authoritative graph state."""
    errors: list[str] = []
    if isinstance(final_state, dict):
        errors = [_safe_error_text(e) for e in (final_state.get("errors") or []) if e]

    if not isinstance(final_state, dict) or not final_state:
        return "failed", "missing_final_state", errors, False

    run = final_state.get("run")
    status = str(run.get("status") or "").strip().lower() if isinstance(run, dict) else ""
    outcome = str(run.get("outcome") or "").strip().lower() if isinstance(run, dict) else ""
    verification_passed = final_state.get("verification_passed")
    last_result = final_state.get("last_result")
    last_error = (
        str(last_result.get("error") or "")
        if isinstance(last_result, dict) and last_result.get("error")
        else ""
    )

    report = final_state.get("quality_report")
    verification = final_state.get("verification")
    settlement = report.get("settlement") if isinstance(report, dict) else None
    if settlement not in ("rollback_failed", "commit_unconfirmed", "rollback_unconfirmed", "deferred") and isinstance(verification, dict):
        settlement = verification.get("settlement")
    if settlement in ("rollback_failed", "commit_unconfirmed", "rollback_unconfirmed", "deferred"):
        return "failed", f"settlement_{settlement}", errors, False
    if status in _CANCEL_STATUSES or outcome in _CANCEL_STATUSES:
        return "cancelled", None, errors, True

    is_failed = (
        status in _FAILURE_STATUSES
        or outcome in _FAILURE_STATUSES
        or verification_passed is False
        or bool(last_error)
    )
    if is_failed:
        raw_error = (
            errors[-1]
            if errors
            else _safe_error_text(last_error)
            if last_error
            else f"Run ended with status={status or outcome or 'failed'}"
        )
        return "failed", raw_error, errors, False

    normalized = status or outcome
    if normalized in _NON_TERMINAL_STATUSES:
        return (
            "failed",
            _safe_error_text(f"Run ended with non-terminal status={normalized}"),
            errors,
            False,
        )

    if normalized in _SUCCESS_STATUSES or (not status and outcome in _SUCCESS_STATUSES):
        return "completed", None, errors, False

    return (
        "failed",
        _safe_error_text(
            f"Run ended with missing or unknown status={normalized or 'none'}"
        ),
        errors,
        False,
    )


def _apply_run_status(
    response: Dict[str, Any], final_state: Any
) -> Dict[str, Any]:
    """Attach the fail-closed status fields to an otherwise complete envelope."""
    run_status, error_text, errors, cancelled = _derive_run_status(final_state)
    response["ok"] = run_status == "completed"
    response["status"] = run_status
    if cancelled:
        response["canceled"] = True
        response["cancelled"] = True
    if error_text is not None:
        response["error"] = error_text
    if errors:
        response["errors"] = errors
    return response


def _build_success_response(orch: Any, final_state: Dict[str, Any]) -> Dict[str, Any]:
    """Build the run_agent_once response from final graph state (fail-closed)."""
    if final_state:
        guilogger.info(
            f"Final state verified reads: {final_state.get('verified_reads')}"
        )

    _sync_msg_mgr_with_final_history(orch, final_state)

    extracted = _extract_assistant_and_tool_results(final_state)
    assistant_msgs = extracted["assistant_msgs"]
    tool_results = extracted["tool_results"]
    last_tool_name = extracted["last_tool_name"]

    guilogger.info(
        f"Graph execution completed in {final_state.get('rounds', 0) if final_state else 0} rounds"
        if final_state
        else "Graph execution completed"
    )

    if final_state is not None:
        final_state["_session_modified_files"] = list(getattr(orch, "_session_modified_files", []))
    try:
        if hasattr(orch, "_publish_session_changes"):
            orch._publish_session_changes()
    except Exception:
        pass

    history = final_state.get("history", []) if final_state else []
    work_summary = _generate_work_summary(final_state, history)
    assistant_message = _build_assistant_message(
        assistant_msgs, tool_results, last_tool_name
    )

    from src.core.orchestration.task_receipt import (
        TaskLifecycleClock,
        build_task_receipt,
    )

    _raw_clock = getattr(orch, "_lifecycle_clock", None)
    _clock = _raw_clock if isinstance(_raw_clock, TaskLifecycleClock) else None
    if _clock is not None:
        _clock.mark_result_flush_start()
    orch.cost_tracker.flush(task_id=getattr(orch, "_current_task_id", ""))
    orch.flush_execution_trace()
    if _clock is not None:
        _clock.mark_result_flush_end()

    if assistant_message:
        try:
            _sid = getattr(orch, "_current_task_id", None)
            try:
                _tname = _threading.current_thread().name
            except Exception:
                _tname = "unknown"
            guilogger.debug(
                "inference_loop: add_message (session=%r, role=%s, thread=%s)",
                _sid,
                "assistant",
                _tname,
            )
            orch.session_store.add_message(
                session_id=_sid,
                role="assistant",
                content=assistant_message.strip(),
            )
        except Exception:
            pass

    response: Dict[str, Any] = {
        "assistant_message": assistant_message.strip(),
        "work_summary": work_summary,
        "dry_run_intercepted": list(getattr(orch, "_dry_run_log", [])),
    }
    if final_state and final_state.get("quality_report"):
        response["quality_report"] = final_state["quality_report"]
    try:
        totals = orch.cost_tracker.token_totals()
        response["usage"] = {
            "input_tokens": int(totals.get("input_tokens", 0)),
            "output_tokens": int(totals.get("output_tokens", 0)),
        }
    except Exception:
        pass

    # REM-02 / C-1: every envelope carries an explicit, fail-closed status.
    # Non-terminal or missing authoritative state is a failure, not success.
    envelope = _apply_run_status(response, final_state)
    if _clock is not None:
        envelope["timings"] = _clock.to_timings_dict()
    raw_tid = getattr(orch, "_current_task_id", "")
    envelope["receipt"] = build_task_receipt(
        result=envelope,
        final_state=final_state,
        clock=_clock,
        task_id=raw_tid if isinstance(raw_tid, str) else "",
    )
    return envelope


def _call_model_fallback_sync(
    *,
    orch: Any,
    prompt: str,
    full_system_prompt: str,
    streaming_enabled: bool,
) -> Any:
    """Call the model directly as a best-effort fallback after graph failure."""
    from src.core.inference.llm_manager import call_model

    provider_name = None
    model_name = None
    try:
        provider_name, model_name = _resolve_provider_and_model(orch)
    except Exception:
        provider_name, model_name = None, None

    messages_for_model = [
        {"role": "system", "content": full_system_prompt},
        {"role": "user", "content": prompt},
    ]
    try:
        _call_coro = call_model(
            messages_for_model,
            provider=provider_name,
            model=model_name,
            stream=streaming_enabled,
            format_json=False,
        )
        try:
            asyncio.get_running_loop()

            _ctx = _cv.copy_context()
            _fb_executor = getattr(orch, "_graph_executor", None)
            if _fb_executor is not None:
                return _fb_executor.submit(_ctx.run, asyncio.run, _call_coro).result()

            import concurrent.futures as _cf_fb

            with _cf_fb.ThreadPoolExecutor(max_workers=1) as _ex:
                return _ex.submit(_ctx.run, asyncio.run, _call_coro).result()
        except RuntimeError:
            return asyncio.run(_call_coro)
    except Exception:
        return None


def _extract_fallback_response_content(resp: Any) -> str:
    """Extract assistant content from a direct call_model fallback response."""
    content = ""
    if isinstance(resp, dict):
        _choices = resp.get("choices")
        if _choices and len(_choices) > 0:
            ch = _choices[0].get("message") if isinstance(_choices[0], dict) else None
        else:
            ch = resp.get("message")
        if isinstance(ch, str):
            content = ch
        elif isinstance(ch, dict):
            content = ch.get("content") or ""
    return content


def _build_graph_failure_response(
    *,
    orch: Any,
    error: Exception,
    prompt: str,
    full_system_prompt: str,
    streaming_enabled: bool,
) -> Dict[str, Any]:
    """Build the fallback response after graph execution fails."""
    safe_error = _safe_error_text(error)
    guilogger.error("Graph execution failed: %s", safe_error)
    orch.msg_mgr.append("user", f"Error during tool execution: {safe_error}")

    def _failure_envelope(content: str = "") -> Dict[str, Any]:
        return {
            "ok": False,
            "status": "failed",
            "assistant_message": content,
            "work_summary": "",
            "error": "graph_failed",
            "exception": safe_error,
            "dry_run_intercepted": list(getattr(orch, "_dry_run_log", [])),
        }

    try:
        resp = _call_model_fallback_sync(
            orch=orch,
            prompt=prompt,
            full_system_prompt=full_system_prompt,
            streaming_enabled=streaming_enabled,
        )
        content = _extract_fallback_response_content(resp)

        if content:
            try:
                orch.msg_mgr.append("assistant", content)
            except Exception:
                pass

        orch.cost_tracker.flush(task_id=getattr(orch, "_current_task_id", ""))
        orch.flush_execution_trace()
        return _failure_envelope(content if content else "")
    except Exception:
        orch.cost_tracker.flush(task_id=getattr(orch, "_current_task_id", ""))
        orch.flush_execution_trace()
        return _failure_envelope()
