"""Graph-round execution helpers for the inference loop."""

from __future__ import annotations

import asyncio
import contextvars as _cv
from pathlib import Path
from typing import Any, Dict, Optional

from src.core.logger import logger as guilogger
from src.core.orchestration.graph.routing_constants import MAX_GRAPH_ROUNDS


def _run_graph_round_sync(graph: Any, orch: Any, state_to_run: Dict[str, Any]) -> Dict[str, Any]:
    """Run one graph round synchronously for the provided state."""
    from src.core.orchestration.graph.checkpoint_saver import thread_key

    return asyncio.run(
        graph.ainvoke(
            state_to_run,
            {
                "configurable": {"orchestrator": orch, "thread_id": thread_key(orch)},
                "recursion_limit": 50,
            },
        )
    )


def _execute_graph_round(
    *,
    graph: Any,
    orch: Any,
    graph_executor: Any,
    current_state: Dict[str, Any],
) -> Dict[str, Any]:
    """Execute one graph round, reusing the orchestrator graph executor when needed."""
    try:
        asyncio.get_running_loop()
        _ctx = _cv.copy_context()
        future = graph_executor.submit(
            _ctx.run,
            _run_graph_round_sync,
            graph,
            orch,
            current_state,
        )
        return future.result()
    except RuntimeError:
        return _run_graph_round_sync(graph, orch, current_state)


def _prepare_next_round_state(
    *,
    final_state: Dict[str, Any],
    current_state: Dict[str, Any],
    orch: Any,
    cancel_event: Any,
) -> Dict[str, Any]:
    """Prepare the next graph-round state while preserving execution context."""
    _next_history = final_state.get("history", [])
    if _next_history and _next_history[-1].get("role") == "assistant":
        _next_history = list(_next_history) + [
            {
                "role": "user",
                "content": (
                    "Continue. If the task is already complete, "
                    "output STATUS: complete with no tool call."
                ),
            }
        ]

    _prev_working_dir = current_state.get("working_dir")
    _prev_system_prompt = current_state.get("system_prompt")

    # P2-T4: context-budget compaction — scale threshold to runtime.policy.context_window
    # when present (falling back to 6 000 tokens for bare legacy states) and preserve
    # TurnGroup atomicity on recent slices so assistant.tool_calls + role="tool" stay paired.
    _rt_policy = ((final_state.get("runtime") or current_state.get("runtime") or {}).get("policy") or {})
    _ctx_win = int(_rt_policy.get("context_window") or 0) if isinstance(_rt_policy, dict) else 0
    _trig_ratio = float(_rt_policy.get("compaction_trigger_ratio") or 0.75) if isinstance(_rt_policy, dict) else 0.75
    _HISTORY_TOKEN_THRESHOLD = max(6000, int(_ctx_win * _trig_ratio)) if _ctx_win > 0 else 6000
    try:
        from src.core.memory.distiller import (  # noqa: PLC0415
            _KEEP_RECENT as _KEEP_RECENT_MSGS,
            compact_messages_to_prose as _compact,
            _estimate_tokens as _est,
        )
        from src.core.orchestration.graph.nodes.compact_node import group_atomic_turns

        _token_est = _est(_next_history)
        if _token_est > _HISTORY_TOKEN_THRESHOLD:
            _wdir = _prev_working_dir or final_state.get("working_dir") or ""
            _prose = _compact(_next_history, Path(_wdir) if _wdir else None)
            if _prose:
                _groups = group_atomic_turns(list(_next_history))
                _recent_groups_rev: list[list[dict[str, Any]]] = []
                _msg_acc = 0
                for _grp in reversed(_groups):
                    if _recent_groups_rev and _msg_acc + len(_grp) > _KEEP_RECENT_MSGS:
                        break
                    _recent_groups_rev.append(_grp)
                    _msg_acc += len(_grp)
                _recent = [m for g in reversed(_recent_groups_rev) for m in g]
                _tail_user = (
                    _recent[-1] if _recent and _recent[-1].get("role") == "user" else None
                )
                if _tail_user is not None:
                    _recent = _recent[:-1] if len(_recent) > 1 else []
                while _recent and _recent[0].get("role") in ("tool", "assistant"):
                    _recent.pop(0)
                from src.core.memory.compaction_marker import serialize_compaction_summary

                _next_history = (
                    [
                        serialize_compaction_summary(
                            f"<summary>\nConversation summary:\n{_prose}\n</summary>",
                            source="round_loop",
                            preserved_count=len(_recent),
                        )
                    ]
                    + _recent
                    + [
                        {
                            "role": "user",
                            "content": (
                                "Continue. If the task is already complete, "
                                "output STATUS: complete with no tool call."
                            ),
                        }
                    ]
                )
    except Exception as _compact_exc:
        guilogger.debug(
            "_prepare_next_round_state: compaction failed (non-fatal): %s", _compact_exc
        )

    try:
        # P3.2: attribute this round's file changes to the plan step in force.
        # The plan can only change between graph invocations, never between tool
        # calls inside one loop, so once per round is the right granularity.
        from src.core.orchestration.change_log import set_change_context

        set_change_context(orch, final_state)
    except Exception as _ctx_exc:
        guilogger.debug("inference_loop: change context not published: %s", _ctx_exc)

    return {
        **final_state,
        "history": _next_history,
        "verified_reads": final_state.get("verified_reads")
        or list(orch._session_read_files),
        "next_action": None,
        "last_result": None,
        "errors": [],
        "working_dir": _prev_working_dir or final_state.get("working_dir"),
        "system_prompt": _prev_system_prompt or final_state.get("system_prompt"),
        "deterministic": getattr(orch, "deterministic", False),
        "seed": getattr(orch, "seed", None),
        "cancel_event": cancel_event,
        "tool_last_used": final_state.get("tool_last_used") or {},
        "files_read": final_state.get("files_read") or {},
        "step_retry_counts": final_state.get("step_retry_counts") or {},
    }


def _build_loop_exit_response(
    *,
    final_state: Dict[str, Any],
    cancel_event: Any,
) -> Optional[Dict[str, Any]]:
    """Build early-return payloads for cancellation and loop-detected exits."""
    if cancel_event and hasattr(cancel_event, "is_set") and cancel_event.is_set():
        # H-3 / P3: Rollback failure on a cancelled run MUST surface as failed /
        # recovery-required rather than a clean cancellation, preserving
        # quality_report, errors, and residual file metadata for CLI & receipts.
        state_map = final_state if isinstance(final_state, dict) else {}
        qr = state_map.get("quality_report")
        qr_dict = qr if isinstance(qr, dict) else {}
        ver = state_map.get("verification")
        ver_dict = ver if isinstance(ver, dict) else {}
        errors = list(state_map.get("errors") or [])
        residual = list(state_map.get("settlement_residual_files") or [])
        settlement = str(
            qr_dict.get("settlement") or ver_dict.get("settlement") or ""
        ).strip().lower()
        rollback_failed = (
            settlement == "rollback_failed"
            or "settlement_rollback_failed" in errors
            or bool(residual)
        )
        if rollback_failed:
            guilogger.error(
                "Orchestrator: Task canceled with rollback_failed; returning failed recovery-required response"
            )
            payload: Dict[str, Any] = {
                "ok": False,
                "status": "failed",
                "error": "settlement_rollback_failed",
                "errors": errors or ["settlement_rollback_failed"],
                "assistant_message": (
                    "[red]✗ Task canceled, but rollback failed. Manual recovery is required.[/red]"
                ),
                "canceled": True,
                "cancelled": True,
            }
            if qr_dict:
                payload["quality_report"] = qr_dict
            if residual:
                payload["settlement_residual_files"] = residual
            return payload

        guilogger.info("Orchestrator: Task was canceled, returning cancel response")
        return {
            "ok": False,
            "status": "cancelled",
            "assistant_message": "[yellow]⚠ Task canceled by user.[/yellow]",
            "canceled": True,
            "cancelled": True,
        }

    if final_state:
        errors = final_state.get("errors", [])
        if any(e.startswith("infinite_loop") for e in errors):
            error_type = next(
                (e for e in errors if e.startswith("infinite_loop")),
                "infinite_loop",
            )
            guilogger.error(f"inference_loop: terminated due to {error_type}")

            if error_type == "infinite_loop_tool_limit":
                _actual_limit = MAX_GRAPH_ROUNDS
                try:
                    from src.core.config_loader import get as _cg
                    _v = _cg("max_graph_rounds")
                    if isinstance(_v, int) and _v > 0:
                        _actual_limit = _v
                except Exception:
                    pass
                msg = (
                    f"[red]⚠ Task stopped: Maximum graph-round limit ({_actual_limit}) reached.[/red]\n\n"
                    "The agent made too many tool-call rounds without completing the task. "
                    "Consider increasing `max_graph_rounds` in agent_config.yaml, or "
                    "break the task into smaller steps."
                )
            else:
                msg = (
                    "[red]⚠ Task stopped: The agent entered an infinite loop and was terminated.[/red]\n\n"
                    "This may indicate the model is having trouble generating valid tool calls. "
                    "Try providing more specific instructions or a simpler task."
                )

            return {
                "ok": False,
                "status": "failed",
                "error": error_type,
                "assistant_message": msg,
                "loop_detected": True,
                "error_type": error_type,
                "final_state": final_state,
            }

    return None
