"""Graph-round execution helpers for the inference loop."""

from __future__ import annotations

import asyncio
import contextvars as _cv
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
