"""Response-building helpers for the inference loop."""

from __future__ import annotations

import asyncio
import json
import re
import threading as _threading
from typing import Any, Dict, Optional

from src.core.logger import logger as guilogger
from src.core.orchestration.tool_result_formatter import (
    format_tool_result as _format_tool_result,
)
from src.core.orchestration.this_run import (
    answer_of_a_failed_call,
    say_when_nothing_changed,
    without_earlier_work,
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


#: FA26-86: the fields the task-boundary sync carries besides role and content.
#: The thought fields must survive the boundary: the earlier task's last
#: request included them (FA26-35 sends thinking back on Basalt; the Anthropic
#: adapter replays signed thinking blocks), so a request that drops them
#: diverges at the first dropped thought and the server reads everything
#: after it again.  What a provider refuses is stripped at send time by the
#: adapter, never here.
_CARRIED_MESSAGE_FIELDS = (
    "tool_calls",
    "tool_call_id",
    "name",
    "reasoning_content",
    "thinking_blocks",
)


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
                    extras = {k: turn[k] for k in _CARRIED_MESSAGE_FIELDS if k in turn and turn[k] is not None}
                    orch.msg_mgr.append(turn.get("role", "user"), turn.get("content", ""), **extras)
                return

            if len(normalized_history) <= msg_count_before:
                return

            new_turns = normalized_history[msg_count_before:]
            for turn in new_turns:
                extras = {k: turn[k] for k in _CARRIED_MESSAGE_FIELDS if k in turn and turn[k] is not None}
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


_UNSETTLED = ("rollback_failed", "commit_unconfirmed", "rollback_unconfirmed")


def _limit_reason(final_state: Any) -> str:
    """Why a run stopped at its limit, or "" (FA26-26).  A failed undo comes first."""
    state = final_state if isinstance(final_state, dict) else {}
    run = state.get("run")
    stopped_at = str(run.get("stopped_at") or "") if isinstance(run, dict) else ""
    settled = [
        block.get("settlement") for block in (state.get("quality_report"), state.get("verification"))
        if isinstance(block, dict)
    ]
    if not stopped_at or any(value in _UNSETTLED for value in settled):
        return ""
    undone = " Unverified changes were undone." if "rolled_back" in settled else ""
    return f"Stopped before the task was finished: {stopped_at}.{undone}"


def _final_message(final_state: Any, message: str) -> str:
    """The stop reason instead of the last tool output or an unfinished thought."""
    return _limit_reason(final_state) or message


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
    limit = _limit_reason(final_state)
    if limit and status == "failed":
        return "failed", limit, errors, False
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


def _format_completion_log(final_state: Optional[Dict[str, Any]]) -> str:
    """Completion log line carrying the REAL turn counters (TG-9).

    The legacy ``rounds`` key is initialized to 0 and never incremented by
    the frontier loop (the loop tracks turns locally and writes them to
    ``state["run"]`` on exit), so logs used to read "completed in 0 rounds"
    and masked the true turn count.  Report ``run.turns`` / ``run.tool_calls``
    instead; the dead ``rounds`` key is left untouched because the
    round-0 perception gate in repo_context reads it.
    """
    if not final_state:
        return "Graph execution completed"
    run_state = final_state.get("run") or {}
    try:
        turns = int(run_state.get("turns") or 0)
    except (TypeError, ValueError):
        turns = 0
    try:
        tool_calls = int(run_state.get("tool_calls") or 0)
    except (TypeError, ValueError):
        tool_calls = 0
    # TG-16: batch rate (tool calls per turn) makes serialization friction
    # visible — small models that cannot batch regress here first.
    batch_rate = (tool_calls / turns) if turns > 0 else 0.0
    return (
        f"Graph execution completed in {turns} turns "
        f"({tool_calls} tool calls, {batch_rate:.1f} calls/turn)"
    )


def _build_usage_payload(orch: Any, final_state: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Build the TG-16 economy-telemetry usage payload for the run envelope.

    Carries the cache counters, hit rate, LLM call count and the REAL run
    counters (turns / tool calls) so cache regressions are visible in the
    headless JSON envelope without ring-buffer forensics.  Returns ``None``
    when the cost tracker is unavailable (the envelope then omits ``usage``
    exactly as before).
    """
    try:
        totals = orch.cost_tracker.token_totals()
    except Exception:
        return None
    run_state = (final_state or {}).get("run") or {}
    try:
        turns = int(run_state.get("turns") or 0)
    except (TypeError, ValueError):
        turns = 0
    try:
        tool_calls = int(run_state.get("tool_calls") or 0)
    except (TypeError, ValueError):
        tool_calls = 0
    try:
        hit_rate = float(totals.get("cache_hit_rate", 0.0) or 0.0)
    except (TypeError, ValueError):
        hit_rate = 0.0
    # TG-32: per-call cache series so consumers can decompose the hit rate
    # (cold first call vs mid-run churn).  Tolerate trackers that predate
    # the series (mocks, older orchestrators) with an empty list.
    try:
        _series_fn = getattr(orch.cost_tracker, "per_call_cache_series", None)
        per_call_cache = [dict(e) for e in _series_fn()] if callable(_series_fn) else []
    except Exception:
        per_call_cache = []
    return {
        "input_tokens": int(totals.get("input_tokens", 0) or 0),
        "output_tokens": int(totals.get("output_tokens", 0) or 0),
        "cached_tokens": int(totals.get("cache_read_tokens", 0) or 0),
        "cache_creation_tokens": int(totals.get("cache_creation_tokens", 0) or 0),
        "cache_hit_rate": round(hit_rate, 4),
        "llm_calls": int(totals.get("llm_calls", 0) or 0),
        "turns": turns,
        "tool_calls": tool_calls,
        "per_call_cache": per_call_cache,
    }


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

    guilogger.info(_format_completion_log(final_state))

    if final_state is not None:
        final_state["_session_modified_files"] = list(getattr(orch, "_session_modified_files", []))
    try:
        if hasattr(orch, "_publish_session_changes"):
            orch._publish_session_changes()
    except Exception:
        pass

    history = final_state.get("history", []) if final_state else []
    work_summary = _generate_work_summary(final_state, history)
    assistant_message = answer_of_a_failed_call(final_state) or _final_message(
        final_state, _build_assistant_message(assistant_msgs, tool_results, last_tool_name)
    )
    if assistant_msgs and not str(assistant_msgs[-1] or "").strip() and not _limit_reason(final_state):
        from src.core.orchestration.graph.unfinished_answer import answer_without_text

        _changed = (final_state or {}).get("modified_files") or []
        assistant_message = answer_without_text(map(str, _changed), str(orch.working_dir)) or assistant_message

    from src.core.orchestration.unfinished import closing_words

    _more = closing_words(orch, final_state, _derive_run_status(final_state)[0] == "completed")
    assistant_message = "\n\n".join(part for part in (assistant_message, _more) if part)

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
    try:
        from src.core.orchestration.run_journal import end_run

        _rj_status = _derive_run_status(final_state)
        end_run(orch, outcome=_rj_status[0], reason=str(_rj_status[1] or ""))
    except Exception:
        pass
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
    _usage_payload = _build_usage_payload(orch, final_state)
    if _usage_payload is not None:
        response["usage"] = _usage_payload

    # REM-02 / C-1: every envelope carries an explicit, fail-closed status.
    # Non-terminal or missing authoritative state is a failure, not success.
    envelope = _apply_run_status(response, final_state)
    if _clock is not None:
        envelope["timings"] = _clock.to_timings_dict()
    raw_tid = getattr(orch, "_current_task_id", "")
    envelope["receipt"] = without_earlier_work(orch, final_state, build_task_receipt(
        result=envelope,
        final_state=final_state,
        clock=_clock,
        task_id=raw_tid if isinstance(raw_tid, str) else "",
        orchestrator=orch,
    ))
    from src.core.orchestration.durable_step_state import persist_terminal_receipt

    persist_terminal_receipt(orch, final_state, envelope["receipt"])
    return envelope


def _build_graph_failure_response(
    *,
    orch: Any,
    error: Exception | asyncio.CancelledError,
    state: Dict[str, Any],
) -> Dict[str, Any]:
    """Settle an exceptional run without re-entering the graph or provider."""
    from src.core.orchestration.graph.nodes.finalize_node import (
        _settlement_failure_errors,
        rollback_open_step,
    )
    from src.core.orchestration.graph.quality_report import build_quality_report
    from src.core.orchestration.task_receipt import build_task_receipt

    safe_error = _safe_error_text(error)
    guilogger.error("Graph execution interrupted: %s", type(error).__name__)
    cancelled = isinstance(error, asyncio.CancelledError)
    state = dict(state)
    state["modified_files"] = list(getattr(orch, "_session_modified_files", ()) or ())
    state["verification_passed"] = False
    state["verification_result"] = {"cancelled": True} if cancelled else {"error": "graph_failed"}

    snapshot_id = getattr(orch, "_step_snapshot_id", None)
    clock = getattr(orch, "_lifecycle_clock", None)
    previous_report = state.get("quality_report") or {}
    settlement = previous_report.get("settlement", "no_open_snapshot")
    if isinstance(snapshot_id, str) and snapshot_id and settlement != "rollback_failed":
        if clock is not None:
            clock.mark_settlement_start()
        settlement, residual = rollback_open_step(orch, state, snapshot_id)
        if clock is not None:
            clock.mark_settlement_end(settlement)
        state["settlement_snapshot_id"] = snapshot_id
        state["settlement_residual_files"] = residual

    recovery_required = settlement == "rollback_failed"
    status = "cancelled" if cancelled and not recovery_required else "failed"
    state["run"] = {"status": status, "outcome": status}
    report = build_quality_report(state, settlement)
    response: Dict[str, Any] = {
        "ok": False,
        "status": status,
        "assistant_message": (
            "The run stopped and rollback failed. Manual recovery is required."
            if recovery_required else
            "The run was cancelled." if cancelled else
            "The run stopped because of an internal error."
        ),
        "work_summary": "",
        "quality_report": report,
        "dry_run_intercepted": list(getattr(orch, "_dry_run_log", [])),
    }
    if recovery_required:
        response["error"] = "settlement_rollback_failed"
        response["errors"] = _settlement_failure_errors(state.get("settlement_residual_files") or [])
    elif cancelled:
        response["cancelled"] = True
    else:
        response["error"] = "graph_failed"
        response["exception"] = safe_error

    task_id = getattr(orch, "_current_task_id", "")
    try:
        orch.cost_tracker.flush(task_id=task_id)
        orch.flush_execution_trace()
    except Exception:
        guilogger.warning("Could not flush diagnostics for interrupted run")
    try:
        from src.core.orchestration.run_journal import end_run

        end_run(
            orch,
            outcome="cancelled" if cancelled else "graph_failed",
            reason=str(response.get("error") or ""),
        )
    except Exception:
        pass
    if clock is not None:
        clock.mark_result_flush_start()
        clock.mark_result_flush_end()
        response["timings"] = clock.to_timings_dict()
    response["receipt"] = say_when_nothing_changed(orch, build_task_receipt(
        result=response, final_state=state, clock=clock, task_id=task_id,
        orchestrator=orch,
    ))
    from src.core.orchestration.durable_step_state import persist_terminal_receipt

    persist_terminal_receipt(orch, state, response["receipt"])
    return response
